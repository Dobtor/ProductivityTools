# -*- coding: utf-8 -*-
"""步驟（專案第一層任務）：套用交辦範本、開始、完成。

是否完成、目前步驟、未完成待辦的判斷都在 project_progress.py、project_task_todo.py，這裡只用不重寫。
"""
from datetime import datetime, time

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import clean_context

from odoo.addons.project.models.project_task import CLOSED_STATES

STARTED_STATES = ('doing', 'wait_customer', 'wait_third')


class ProjectTask(models.Model):
    _inherit = 'project.task'

    activity_plan_id = fields.Many2one(
        'mail.activity.plan', string='To-do Template', domain="[('res_model', '=', 'project.task')]",
        help='To-dos created for this step.')
    step_started = fields.Boolean(string='Step Started', copy=False)
    todo_applied = fields.Boolean(string='To-do Template Applied', copy=False)
    todo_auto = fields.Boolean(
        string='Apply Automatically', default=True,
        help='Create the to-dos of the template when the previous step is completed.')

    def write(self, vals):
        if self._step_duration_follows(vals):
            if len(self) > 1:
                # 每個步驟的工期不同，分開寫
                return all([task.write(dict(vals)) for task in self])
            vals = dict(vals, **self._step_duration_values(vals))
        flow = self._step_flow_tasks() if {'stage_id', 'state'} & vals.keys() else self.browse()
        if flow and self.env.context.get('skip_auto_complete') and vals == {'state': '1_done'}:
            # 甘特圖在子任務全部完成時會自動完成上層；步驟要由人確認，而且不可略過待辦檢查
            return (self - flow).write(vals) if self - flow else True
        steps = flow.filtered(lambda task: not task._is_step_done())
        steps._step_check_closing(vals)
        result = super().write(vals)
        # 使用者直接改階段也算開始，否則「完成步驟」按鈕不會出現；待辦不在這裡建立
        if vals.get('stage_id') and 'step_started' not in vals:
            if self.env['project.task.type'].browse(vals['stage_id']).sudo().step_state in STARTED_STATES:
                # sudo：入口網站協作者可以搬任務，但不能讀寫這個內部欄位
                self.sudo().filtered(lambda task: not task.step_started).step_started = True
        steps._step_after_closing()
        (flow - steps)._step_after_reopening(vals)
        return result

    def _step_duration_follows(self, vals):
        """有甘特圖時，步驟被前一步推遲、或重新排程，都用「計劃工期」重算完成日。
        所以人改了開始日或完成日，工期要一起改，否則下次被推遲就變回預設的一天。
        甘特圖自己算好日期的寫入（拖曳、順延帶的兩個 context）會保留工期，明確指定工期的寫入也不處理。"""
        return (
            bool(self) and 'plan_duration' in self._fields and 'plan_duration' not in vals
            and bool({'date_start', 'date_end'} & vals.keys()) 
            and not self.env.context.get('skip_date_snap') and not self.env.context.get('skip_cascade_push')
            and bool(self._step_flow_tasks()))

    def _step_duration_values(self, vals):
        self.ensure_one()
        if self not in self._step_flow_tasks() or self.child_ids:
            return {}
        start, end = (
            fields.Datetime.to_datetime(vals[name]) if name in vals else self[name] for name in ('date_start', 'date_end'))
        hours = self.project_id._step_work_hours(start, end)
        return {'plan_duration': hours} if hours else {}

    def _step_flow_tasks(self):
        """專案有在用步驟流程的步驟。沒設定步驟狀態也沒套範本的一般任務不算，行為不變。"""
        return self.sudo().filtered(
            lambda task: task.project_id and not task.parent_id
            and (task.activity_plan_id or any(task.project_id.type_ids.mapped('step_state')))
        ).sudo(self.env.su)

    def _step_check_closing(self, vals):
        """直接拖到完成、或直接改成已完成，和「完成步驟」按鈕同一個條件。取消步驟不擋。"""
        if not self or vals.get('state') == '1_canceled':
            return
        stage = self.env['project.task.type'].sudo().browse(vals.get('stage_id') or [])
        if vals.get('state') == '1_done' or stage.step_state == 'done':
            self._step_check_open_todos()

    def _step_check_open_todos(self):
        self.invalidate_recordset(['open_activity_count'])
        for task in self:
            if task.open_activity_count:
                raise UserError(_(
                    '"%(step)s" still has %(count)s open to-dos. Complete them first.',
                    step=task.name, count=task.open_activity_count))

    def _step_after_closing(self):
        """步驟剛完成或取消：階段與狀態補成一致，並開始下一步。"""
        # 入口網站協作者可以搬任務，但沒有權限建立下一步的待辦
        closed = (self.sudo() if self.env.user.share else self).filtered(lambda task: task._is_step_done())
        for task in closed:
            if task.state != '1_canceled':
                task._step_set_stage('done')
                if task.state != '1_done':
                    task.state = '1_done'
        for project in closed.project_id:
            project._current_step()._step_start()

    def _step_after_reopening(self, vals):
        """完成時階段與狀態會一起改，重新開啟也要一起，否則只改其中一個還是算完成。"""
        for task in self.sudo() if self.env.user.share else self:
            if 'state' in vals and task.state not in CLOSED_STATES and task.stage_id.step_state == 'done':
                task._step_set_stage('doing')
            elif vals.get('stage_id') and 'state' not in vals and task.state == '1_done' \
                    and task.stage_id.step_state in ('todo', *STARTED_STATES):
                task.state = '01_in_progress'

    # ===== 交辦範本 =====

    def _step_planned_start(self):
        """步驟的預定開始日。沒有甘特圖時沒有開始日，由預定完成日往回推範本的工作天數；都沒有用今天。"""
        self.ensure_one()
        if 'date_start' in self._fields and self['date_start']:
            return fields.Date.context_today(self, self['date_start'])
        due = self._step_due()
        if due and self.activity_plan_id:
            return self.project_id._workday_add(
                fields.Date.context_today(self, due), -max(self.activity_plan_id.duration_days - 1, 0))
        return fields.Date.context_today(self)

    def _step_todo_names(self):
        """這個步驟已有的待辦名稱（含已完成；取消、併入的不算）。"""
        self.ensure_one()
        return set(self.env['mail.activity'].with_context(active_test=False).search([
            ('res_model', '=', 'project.task'), ('res_id', '=', self.id),
            ('activity_status', 'not in', ('cancelled', 'merged'))]).mapped('summary'))

    def _step_todo_user(self, template):
        """交辦範本明細對應的人；「套用時詢問」在步驟上就是步驟的負責人。"""
        self.ensure_one()
        on_demand = self.user_ids[:1] or self.project_id.user_id
        return template._determine_responsible(on_demand, self)['responsible'] or self.env['res.users']

    def _step_todo_deadline(self, template, start):
        """到期＝步驟開始加上範本的天數；已經過去的用今天。"""
        self.ensure_one()
        company = self.project_id.company_id or self.env.company
        return max(template.with_company(company)._get_date_deadline(start), fields.Date.context_today(self))

    def _step_create_todos(self, rows):
        """rows：[{template, summary, user, deadline, urgency}]，一次建立。"""
        self.ensure_one()
        today = fields.Date.today()
        vals_list = []
        for row in rows:
            vals = row['template']._prepare_plan_activity_values(self, row['user'], row['deadline'])
            vals.update(
                summary=row['summary'], urgency=row['urgency'], project_id=self.project_id.id,
                # 排進到期當週的看板；排程不接受早於今天（UTC）的日期
                planned_date=max(row['deadline'], today))
            vals_list.append(vals)
        return self.env['mail.activity']._create_each(vals_list)

    def _step_apply_todos(self, start=None):
        """依交辦範本建立待辦，每個步驟只自動套用一次；已有同名待辦的不重複建立。不改變步驟狀態。"""
        for task in self:
            if task.todo_applied or not task.activity_plan_id or task._is_step_done():
                continue
            names = task._step_todo_names()
            base = start or task._step_planned_start()
            rows = []
            for template in task.activity_plan_id.template_ids:
                summary = template.summary or template.activity_type_id.name
                if summary not in names:
                    rows.append({
                        'template': template, 'summary': summary, 'urgency': template.urgency or 'standard',
                        'user': task._step_todo_user(template), 'deadline': task._step_todo_deadline(template, base)})
            task._step_create_todos(rows)
            task.todo_applied = True

    def action_step_apply_plan(self):
        """在單一步驟套用交辦範本：先預覽，可取消或修改個別待辦。"""
        self.ensure_one()
        self.check_access('write')
        if self._is_step_done():
            raise UserError(_('"%(step)s" is already completed.', step=self.name))
        # 清單動作帶來的 default_user_id 等預設值不可套到視窗
        wizard = self.env['dobtor.activity.plan.apply'].with_context(clean_context(self.env.context)).create({
            'task_id': self.id,
            'plan_id': (self.activity_plan_id or self.stage_id.dobtor_activity_plan_id).id,
            'date_start': max(self._step_planned_start(), fields.Date.context_today(self)),
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Apply To-do Template'),
            'res_model': wizard._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    # ===== 開始與完成 =====

    def _step_set_stage(self, *step_states):
        """改成專案中第一個符合步驟狀態的階段；專案沒有設定步驟狀態時不動，以 state 為準。"""
        self.ensure_one()
        stage = self.project_id.sudo().type_ids.filtered(lambda s: s.step_state in step_states).sorted()[:1]
        if stage and stage != self.stage_id:
            self.stage_id = stage.id

    def _step_start(self, apply_todos=True):
        """輪到這個步驟：改為進行中，並在設定為自動時建立待辦。可重複呼叫，不會重複建立。"""
        for task in self:
            if task._is_step_done():
                continue
            if apply_todos and task.todo_auto:
                # 比預定晚開始時，從今天起算
                task._step_apply_todos(max(task._step_planned_start(), fields.Date.context_today(task)))
            if not task.step_started:
                task.step_started = True
            # 已經在等客戶、等機關的不要改回進行中
            if task.stage_id.step_state in (False, 'todo'):
                task._step_set_stage('doing')

    def action_step_done(self):
        """完成步驟並開始下一步；還有未完成待辦時擋下。"""
        self.ensure_one()
        self.check_access('write')
        if self._is_step_done():
            return True
        self._step_check_open_todos()
        self._step_set_stage('done')
        self.state = '1_done'
        # 只有步驟（第一層任務）完成才輪到下一步；完成子任務不影響
        if self.project_id and not self.parent_id:
            self.project_id._current_step()._step_start()
        return True


class ProjectProject(models.Model):
    _inherit = 'project.project'

    def _step_datetime(self, day, hour):
        """使用者時區的日期與整點 → 存檔用的 UTC。"""
        tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
        return tz.localize(datetime.combine(day, time(hour))).astimezone(pytz.utc).replace(tzinfo=None)

    def _step_work_hours(self, start, end):
        """開始日到完成日（都含整天）在專案行事曆上有多少工作時數。"""
        self.ensure_one()
        calendar = 'resource_calendar_id' in self._fields and self.use_calendar and self.resource_calendar_id
        if not calendar or not start or not end:
            return 0.0
        tz = pytz.timezone(self.tz or self.env.user.tz or 'UTC')
        days = sorted(pytz.utc.localize(value).astimezone(tz).date() for value in (start, end))
        return calendar.get_work_hours_count(
            tz.localize(datetime.combine(days[0], time.min)), tz.localize(datetime.combine(days[1], time.max)))

    @api.model
    def _get_standard_step_stages(self):
        """專案沒有任何階段時使用的五個標準階段（行業模組可覆寫成自己的階段）。

        先用現有的共用階段，每種狀態取最多專案在用的一個；五種沒有齊全才建立一組。
        """
        Stage = self.env['project.task.type'].sudo()
        # 名稱直接取欄位選項，中文譯文也就只有一份
        labels = dict(Stage._fields['step_state']._description_selection(self.with_context(lang='en_US').env))
        existing = Stage.search([('step_state', '!=', False), ('user_id', '=', False)])
        found = {}
        for stage in existing.sorted(lambda s: (-len(s.project_ids), s.sequence, s.id)):
            found.setdefault(stage.step_state, stage)
        if all(state in found for state in labels):
            return Stage.browse([found[state].id for state in labels]).sudo(self.env.su)
        stages = Stage.with_context(lang='en_US', default_project_id=False).create([{
            'name': label, 'step_state': state, 'sequence': (index + 1) * 10,
            'fold': state == 'done', 'user_id': False,
        } for index, (state, label) in enumerate(labels.items())])
        for code, _name in self.env['res.lang'].get_installed():
            if code != 'en_US':
                translated = dict(
                    Stage._fields['step_state']._description_selection(self.with_context(lang=code).env))
                for stage in stages:
                    stage.update_field_translations('name', {code: translated[stage.step_state]})
        return stages.with_env(self.env)

    def _ensure_step_stages(self):
        """專案沒有階段才補上標準階段；已有階段的專案不改。"""
        self.ensure_one()
        if self.type_ids:
            return
        stages = self._get_standard_step_stages()
        self.type_ids = [fields.Command.set(stages.ids)]
        for task in self._step_tasks().filtered(lambda t: not t.stage_id):
            task._step_set_stage('done' if task.is_closed else 'todo')

    def action_apply_project_template(self):
        """開啟套用步驟範本的視窗。"""
        self.ensure_one()
        self.check_access('write')
        # 清單動作帶來的預設值（例如 default_user_id）不可套到視窗，否則套用時會蓋掉專案原本的負責人
        wizard = self.env['dobtor.project.template.apply'].with_context(
            clean_context(self.env.context)).create({'project_id': self.id})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Apply Step Template'),
            'res_model': wizard._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'dialog_size': 'extra-large'},
        }

    def _match_steps(self, plans):
        """plans（依步驟順序的清單）各自對應到專案已有的步驟，沒有的為空。一個步驟只對應一次。"""
        self.ensure_one()
        remaining = self._step_tasks()
        matches = [self.env['project.task']] * len(plans)
        for same in (lambda task, plan: task.activity_plan_id == plan, lambda task, plan: task.name == plan.name):
            for index, plan in enumerate(plans):
                if not matches[index]:
                    matches[index] = remaining.filtered(lambda task: same(task, plan))[:1]
                    remaining -= matches[index]
        return matches
