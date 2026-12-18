# -*- coding: utf-8 -*-
"""專案進度：下一步、在等誰、需要處理。

六個欄位共用一個計算並儲存，清單才能篩選、分組、排序。靠 ORM 的待計算佇列收集受影響的專案：
同一交易不管改幾次，到讀取或寫回資料庫時才整批算一次，之後在同一請求重新讀取就是新值。
- 任務、階段、專案的變更由 @api.depends 觸發（連任務狀態被其他任務帶動改變也涵蓋得到）。
- 待辦用 res_model／res_id 指向文件，depends 穿不過去，由 mail.activity 的覆寫呼叫 _queue_progress()。
- 跨日由每日排程更新。
"""
import logging
from collections import defaultdict
from datetime import datetime

import psycopg2
import pytz

from odoo import _, api, fields, models
from odoo.addons.project.models.project_task import CLOSED_STATES
from odoo.exceptions import ValidationError
from odoo.tools import SQL, split_every

_logger = logging.getLogger(__name__)

PROGRESS_COLUMNS = {'next_activity_id': 'int4', 'next_summary': 'varchar', 'next_user_id': 'int4',
                    'next_date': 'date', 'waiting_for': 'varchar', 'attention': 'varchar'}
PROGRESS_FIELDS = tuple(PROGRESS_COLUMNS)


class ProjectTaskType(models.Model):
    _inherit = 'project.task.type'

    step_state = fields.Selection([
        ('todo', 'Not Started'),
        ('doing', 'In Progress'),
        ('wait_customer', 'Waiting for Customer'),
        ('wait_third', 'Waiting for Third Party'),
        ('done', 'Done'),
    ], string='Step Status',
        help='What this stage means for project follow-up. Leave empty when the project is not followed up by steps.')


class ProjectProjectStage(models.Model):
    _inherit = 'project.project.stage'

    progress_state = fields.Selection([
        ('running', 'In Progress'),
        ('paused', 'Paused'),
        ('closed', 'Closed'),
    ], string='Follow-up Status',
        help='Paused projects are never reported as stalled; closed projects are not followed up at all. '
             'When empty, stages folded in Kanban count as closed and the others as in progress.')


class ProjectTask(models.Model):
    _inherit = 'project.task'

    @api.model
    def _step_open_domain(self):
        """未完成的步驟：與 _is_step_done() 相反。"""
        return [
            ('state', 'not in', list(CLOSED_STATES)),
            '|', ('stage_id', '=', False), ('stage_id.step_state', '!=', 'done'),
        ]

    def _is_step_done(self):
        self.ensure_one()
        return self.state in CLOSED_STATES or self.stage_id.step_state == 'done'

    @api.model
    def _step_due_field(self):
        """預定完成日的欄位。原生就有 date_end，但意思是「結案時間」（進入收合階段時寫入）；
        裝了甘特圖（多了 date_start）之後才是預定完成日，所以不可用 date_end 是否存在來判斷。"""
        return 'date_end' if 'date_start' in self._fields else 'date_deadline'

    def _step_due(self):
        """預定完成日（Datetime，UTC）；甘特圖上沒有排日期的任務用截止日。"""
        self.ensure_one()
        return self[self._step_due_field()] or self.date_deadline

    def _step_sorted(self):
        return self.sorted(lambda task: (
            not task._step_due(), task._step_due() or datetime.min, task.sequence, task.id))

    def write(self, vals):
        """記錄專案的動靜：步驟換階段或狀態、回報進度（甘特圖模組的 progress、progress_date）。
        下一步等欄位不在這裡處理，由 project.project 的 @api.depends 觸發。"""
        names = [name for name in ('stage_id', 'state', 'progress', 'progress_date')
                 if name in vals and name in self._fields]
        before = [(task, [task[name] for name in names]) for task in self.sudo()] if names else []
        # 換專案時子任務會跟著走（由 ORM 計算，不會進到它們的 write），所以連同子任務一起比對
        branch = self.env['project.task']
        if {'project_id', 'parent_id'} & vals.keys():
            branch = branch.sudo().with_context(active_test=False).search([('id', 'child_of', self.ids)])
        projects = {task.id: task.project_id.id for task in branch}
        result = super().write(vals)
        branch = branch.filtered(lambda task: task.project_id.id != projects[task.id])
        if branch:
            activities = self.env['mail.activity'].sudo().with_context(active_test=False).search(
                [('res_model', '=', 'project.task'), ('res_id', 'in', branch.ids)])
            activities._project_follow_document({a.id: projects[a.res_id] for a in activities})
        moved = self.env['project.task'].sudo().union(
            *(task for task, values in before if [task[name] for name in names] != values))
        moved.project_id._progress_touch()
        return result


class ProjectProject(models.Model):
    _inherit = 'project.project'

    next_activity_id = fields.Many2one(
        'mail.activity', string='Next To-do', compute='_compute_progress', store=True,
        index='btree_not_null', ondelete='set null')
    next_summary = fields.Char(string='Next Step', compute='_compute_progress', store=True)
    next_user_id = fields.Many2one(
        'res.users', string='Next Assignee', compute='_compute_progress', store=True,
        index='btree_not_null', ondelete='set null')
    next_date = fields.Date(string='Next Due Date', compute='_compute_progress', store=True)
    waiting_for = fields.Selection([
        ('internal', 'Us'),
        ('customer', 'Customer'),
        ('third_party', 'Third Party'),
    ], string='Waiting For', compute='_compute_progress', store=True,
        help='Derived from the step status of the current task stage. Empty when no stage of the project has one.')
    attention = fields.Selection([
        ('overdue', 'Overdue'),
        ('unassigned', 'No Manager'),
        ('stalled', 'Stalled'),
        ('due_soon', 'Due Soon'),
    ], string='Needs Attention', compute='_compute_progress', store=True, group_expand='_group_expand_attention')
    # 只存日期：同一天內第二次動靜不必再寫專案，減少與使用者編輯專案撞在一起
    last_movement_date = fields.Date(
        string='Last Movement', compute='_compute_last_movement_date', store=True,
        help='Last day a to-do was completed, a task changed stage or state, or progress was reported.')
    step_progress = fields.Char(
        string='Steps Done', compute='_compute_step_progress',
        help='Completed and total top-level tasks.')

    # ===== 步驟 =====

    def _steps_search(self, domain=()):
        """第一層任務。順序與「目前步驟」不可因人而異，所以用 sudo 找，再換回原本的身分。"""
        tasks = self.env['project.task'].sudo().with_context(active_test=True).search(
            [('project_id', 'in', self.ids), ('parent_id', '=', False), *domain])
        return tasks.with_env(self.env)

    def _step_tasks(self):
        """步驟＝第一層任務，依預定完成日排序（沒有日期的排最後）。"""
        return self._steps_search().sudo()._step_sorted().with_env(self.env)

    def _open_steps(self):
        return self._steps_search(self.env['project.task']._step_open_domain()).sudo()._step_sorted().with_env(self.env)

    def _current_step(self):
        """目前步驟＝未完成的第一個。"""
        self.ensure_one()
        return self._open_steps()[:1]

    def _progress_depends(self):
        # 用集合去重：沒裝甘特圖時兩個都是 date_deadline
        task_fields = {'parent_id', 'active', 'state', 'stage_id', 'stage_id.step_state', 'name', 'sequence',
                       'user_ids', 'date_deadline', self.env['project.task']._step_due_field()}
        return ['active', 'stage_id', 'stage_id.fold', 'stage_id.progress_state', 'user_id', 'company_id',
                'type_ids.step_state', 'last_movement_date',
                *('tasks.%s' % name for name in sorted(task_fields))]

    @api.depends('tasks.parent_id', 'tasks.active', 'tasks.state', 'tasks.stage_id', 'tasks.stage_id.step_state')
    def _compute_step_progress(self):
        Task = self.env['project.task'].sudo().with_context(active_test=True)
        base = [('project_id', 'in', self.ids), ('parent_id', '=', False)]
        total = dict(Task._read_group(base, ['project_id'], ['__count']))
        remaining = dict(Task._read_group(base + Task._step_open_domain(), ['project_id'], ['__count']))
        for project in self:
            count = total.get(project._origin, 0)
            project.step_progress = '%s / %s' % (count - remaining.get(project._origin, 0), count) if count else False

    # ===== 狀態、時區、天數 =====

    def _progress_state(self):
        """running／paused／closed。封存視為結案；階段沒設定時以收合當結案（不比對階段名稱）。"""
        self.ensure_one()
        project = self.sudo()
        if not project.active:
            return 'closed'
        return project.stage_id.progress_state or ('closed' if project.stage_id.fold else 'running')

    def _progress_timezone(self):
        """判斷「今天」用的時區。不可用 UTC：台灣早上 05:30 的排程，UTC 還是前一天。
        不可用目前使用者的時區：同一個專案由誰觸發都要算出同樣結果。"""
        self.ensure_one()
        project = self.sudo()
        company = project._progress_company()
        return pytz.timezone(
            project.user_id.tz or project.create_uid.tz or company.partner_id.tz or company.resource_calendar_id.tz or 'UTC')

    def _progress_local_date(self, moment=None):
        """UTC 時間（預設現在）在這個專案時區的日期。"""
        return pytz.utc.localize(moment or fields.Datetime.now()).astimezone(self._progress_timezone()).date()

    def _progress_company(self):
        """專案多半沒填公司，依序用負責人的公司、主公司。"""
        self.ensure_one()
        return (self.company_id or self.user_id.company_id
                or self.env.ref('base.main_company', raise_if_not_found=False)
                or self.env['res.company'].search([], limit=1))

    # ===== 計算 =====

    @api.depends(lambda self: self._progress_depends())
    def _compute_progress(self):
        real = self.filtered(lambda project: isinstance(project.id, int))
        for project in self - real:  # 表單編輯中：顯示存檔前的值
            for name in PROGRESS_FIELDS:
                project[name] = project._origin[name]
        if real:
            real._progress_store(PROGRESS_COLUMNS, real._progress_values())

    def _progress_values(self):
        """回傳 {專案 id: {欄位: 值}}。整批查詢，不逐筆。"""
        projects = self.sudo().with_context(active_test=True)
        followed = projects.filtered(lambda p: p._progress_state() != 'closed')
        blank = dict.fromkeys(PROGRESS_FIELDS)
        values = {project.id: dict(blank) for project in projects}
        if not followed:
            return values
        steps = {}
        for task in followed._open_steps():
            steps.setdefault(task.project_id.id, task)
        todos = followed._progress_next_activities()
        for project in followed:
            step = steps.get(project.id, self.env['project.task'].sudo())
            step_due = step._step_due() if step else False
            step_date = project._progress_local_date(step_due) if step_due else None
            activity = todos.get(project.id)
            vals = values[project.id]
            if activity:
                vals.update(
                    next_activity_id=activity.id,
                    next_summary=activity.summary or activity.activity_type_id.name or None,
                    next_user_id=activity.user_id.id or None,
                    next_date=activity.date_deadline or None)
            elif step:
                user = step.user_ids[:1] or project.user_id
                # 這段文字會存起來：用看的人的語言，不用觸發者（排程是英文）的語言
                lang = user.lang or project.user_id.lang or project._progress_company().partner_id.lang
                vals.update(
                    next_summary=project.with_context(lang=lang).env._(
                        'Confirm the step is complete: %(step)s', step=step.name),
                    next_user_id=user.id or None,
                    next_date=step_date)
            if step.stage_id.step_state or any(project.type_ids.mapped('step_state')):
                vals['waiting_for'] = {
                    'wait_customer': 'customer', 'wait_third': 'third_party',
                }.get(step.stage_id.step_state, 'internal')
            vals['attention'] = project._progress_attention(
                [activity.date_deadline if activity else None, step_date])
        return values

    def _progress_attention(self, due_dates):
        """需要處理的原因；一個專案只列一個，順序就是優先順序。"""
        self.ensure_one()
        company = self._progress_company()
        today = self._progress_local_date()
        nearest = min((date for date in due_dates if date), default=None)
        if nearest and nearest < today:
            return 'overdue'
        if not self.user_id:
            return 'unassigned'
        if (self._progress_state() == 'running' and self.last_movement_date
                and (today - self.last_movement_date).days > company.dobtor_stall_days):
            return 'stalled'
        if nearest and (nearest - today).days <= company.dobtor_due_soon_days:
            return 'due_soon'
        return None

    def _progress_activity_links(self):
        """待辦屬於哪個專案：掛在任務上（含子任務）歸任務的專案，掛在專案上歸該專案，
        其餘看待辦自己的專案欄位。與 mail.activity._progress_projects() 同一套規則。
        拆成三段各自用得到索引，待辦多的客戶也不會整表掃描。"""
        ids = list(self.ids)
        self.env['mail.activity'].flush_model(['res_model', 'res_id', 'project_id'])
        self.env['project.task'].flush_model(['project_id'])
        return SQL("""
            SELECT t.project_id, a.id
              FROM project_task t JOIN mail_activity a ON a.res_model = 'project.task' AND a.res_id = t.id
             WHERE t.project_id = ANY(%(ids)s)
             UNION ALL
            SELECT a.res_id, a.id
              FROM mail_activity a
             WHERE a.res_model = 'project.project' AND a.res_id = ANY(%(ids)s)
             UNION ALL
            SELECT a.project_id, a.id
              FROM mail_activity a
             WHERE a.project_id = ANY(%(ids)s) AND a.res_model IS DISTINCT FROM 'project.project'
               AND NOT EXISTS (SELECT 1 FROM project_task t WHERE a.res_model = 'project.task'
                                  AND t.id = a.res_id AND t.project_id IS NOT NULL)
        """, ids=ids)

    def _progress_next_activities(self):
        """每個專案未完成待辦中到期日最早的一件；同日取編號較小者。回傳 {專案 id: 待辦}。"""
        Activity = self.env['mail.activity'].sudo()
        Activity.flush_model(['date_deadline'])
        rows = self.env.execute_query(SQL(
            """ SELECT DISTINCT ON (link.project_id) link.project_id, activity.id
                  FROM (%s) AS link(project_id, id) JOIN mail_activity activity ON activity.id = link.id
                 WHERE activity.id IN %s
                 ORDER BY link.project_id, activity.date_deadline, activity.id """,
            self._progress_activity_links(), Activity._search(Activity._project_todo_domain()).subselect()))
        activities = Activity.browse([activity_id for _project_id, activity_id in rows])
        return {project_id: activity for (project_id, _id), activity in zip(rows, activities)}

    def _progress_store(self, columns, values):
        """直接更新資料庫，且只更新有變的列。columns：{欄位: 資料庫型別}；values：{專案 id: {欄位: 值}}。

        不走 ORM 寫入：那會改專案的 write_date／write_uid，讓沒人編輯過的專案看起來被改過；
        沒變的列不碰，也就不會與正在編輯同一專案的人互相衝突。
        """
        names = list(columns)
        identifiers = SQL(', ').join(map(SQL.identifier, names))
        self.env.cr.execute(SQL(
            'SELECT id, %s FROM project_project WHERE id = ANY(%s) ORDER BY id', identifiers, list(self.ids)))
        changed = []
        for project_id, *current in self.env.cr.fetchall():
            new = [values[project_id][name] for name in names]
            if new != current:
                changed.append([project_id, *new])
        if changed:
            ids, *new_columns = (list(column) for column in zip(*changed))
            self.env.cr.execute(SQL(
                'UPDATE project_project SET %s FROM unnest(%s::int4[], %s) AS v(id, %s) WHERE project_project.id = v.id',
                SQL(', ').join(SQL('%s = v.%s', SQL.identifier(name), SQL.identifier(name)) for name in names),
                ids,
                SQL(', ').join(SQL('%s::%s[]', new, SQL(columns[name])) for name, new in zip(names, new_columns)),
                identifiers))
        self.invalidate_recordset(names, flush=False)
        self.browse([row[0] for row in changed]).modified(names)

    @api.model
    def _group_expand_attention(self, values, domain):
        """分組時依優先順序排列（預設按字母），只列有資料的原因。"""
        return [key for key, _label in self._fields['attention']._description_selection(self.env) if key in values]

    def _compute_last_movement_date(self):
        """起始值，只在新建專案與升級既有資料時計算，之後由 _progress_touch() 更新。
        既有專案用現有紀錄推算，否則升級後全部變成剛有動靜，或全部停滯。"""
        real = self.filtered(lambda project: isinstance(project.id, int))
        for project in self - real:
            project.last_movement_date = project._origin.last_movement_date
        if not real:
            return
        real = real.sudo()
        self.env['project.task'].flush_model(['date_last_stage_update'])
        self.env['mail.activity'].flush_model(['done_date'])
        ids = list(real.ids)
        rows = self.env.execute_query(SQL(
            """ SELECT project_id, max(moment) FROM (
                    SELECT id, create_date FROM project_project WHERE id = ANY(%(ids)s)
                    UNION ALL
                    SELECT project_id, %(task_moment)s FROM project_task WHERE project_id = ANY(%(ids)s)
                    UNION ALL
                    SELECT project_id, create_date FROM project_update WHERE project_id = ANY(%(ids)s)
                    UNION ALL
                    SELECT link.project_id, activity.done_date
                      FROM (%(links)s) AS link(project_id, id)
                      JOIN mail_activity activity ON activity.id = link.id AND activity.done_date IS NOT NULL
                ) AS movement(project_id, moment) GROUP BY project_id """,
            ids=ids, links=real._progress_activity_links(),
            task_moment=SQL('greatest(date_last_stage_update, progress_date)')
            if 'progress_date' in self.env['project.task']._fields else SQL('date_last_stage_update')))
        moments = dict(rows)
        real._progress_store({'last_movement_date': 'date'}, {
            project.id: {'last_movement_date': project._progress_local_date(moments.get(project.id))}
            for project in real})

    # ===== 更新 =====

    def _queue_progress(self):
        """排入同一交易的待計算佇列；讀取這些欄位或寫回資料庫時才整批計算。"""
        projects = self.sudo()
        for name in PROGRESS_FIELDS:
            self.env.add_to_compute(self._fields[name], projects)

    def _refresh_progress(self):
        """立即批次計算並寫入。"""
        self._queue_progress()
        self.sudo()._recompute_recordset(PROGRESS_FIELDS)

    def _progress_touch(self):
        """專案今天有動靜。同一天第二次以後不寫資料庫。"""
        projects = self.sudo()
        projects._recompute_recordset(['last_movement_date'])
        if projects:
            projects._progress_store({'last_movement_date': 'date'}, {
                project.id: {'last_movement_date': project._progress_local_date()} for project in projects})

    def write(self, vals):
        """換專案階段（例如暫停後恢復，停滯要重新起算）與發布專案更新也算動靜。"""
        names = [name for name in ('stage_id', 'last_update_id') if name in vals]
        before = [(project, [project[name] for name in names]) for project in self.sudo()] if names else []
        result = super().write(vals)
        self.env['project.project'].union(
            *(project for project, values in before if [project[name] for name in names] != values))._progress_touch()
        return result

    @api.model
    def _progress_followed_domain(self):
        """未結案的專案：與 _progress_state() 的 closed 相反。"""
        return [
            ('active', '=', True),
            '|', '|', ('stage_id', '=', False), ('stage_id.progress_state', 'in', ('running', 'paused')),
            '&', ('stage_id.progress_state', '=', False), ('stage_id.fold', '=', False),
        ]

    @api.model
    def _cron_refresh_progress(self, batch_size=200, auto_commit=False):
        """每日更新：沒有人動過的專案，跨日後也會變成逾期、停滯或即將到期。

        分批提交，縮短鎖住專案的時間；撞到有人正在寫同一個專案時，這一批重做，不影響其他批。
        """
        ids = self.sudo().search(self._progress_followed_domain(), order='id').ids
        for batch in split_every(batch_size, ids):
            for attempt in range(1, 4):
                try:
                    self.sudo().browse(batch).exists()._refresh_progress()
                    if auto_commit:
                        self.env.cr.commit()
                    break
                except psycopg2.OperationalError:
                    if not auto_commit:
                        raise
                    self.env.cr.rollback()
                    if attempt == 3:
                        _logger.exception('Project progress: %s projects skipped until the next run', len(batch))
        return len(ids)


class ResCompany(models.Model):
    _inherit = 'res.company'

    dobtor_stall_days = fields.Integer(
        string='Stalled After (Days)', default=7,
        help='A project is stalled when nothing moved for more than this number of days.')
    dobtor_due_soon_days = fields.Integer(
        string='Due Soon Within (Days)', default=3,
        help='A project is due soon when its nearest due date is at most this number of days away. 0 means today only.')

    @api.constrains('dobtor_stall_days', 'dobtor_due_soon_days')
    def _check_dobtor_progress_days(self):
        for company in self:
            if company.dobtor_stall_days < 1:
                raise ValidationError(_('"Stalled After" must be at least 1 day.'))
            if company.dobtor_due_soon_days < 0:
                raise ValidationError(_('"Due Soon Within" cannot be negative.'))

    def write(self, vals):
        result = super().write(vals)
        if {'dobtor_stall_days', 'dobtor_due_soon_days'} & vals.keys():
            # 沒填公司的專案會用到負責人的公司或主公司，所以全部重算；沒變的不會寫入
            self.env['project.project'].sudo().search([])._queue_progress()
        return result


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    dobtor_stall_days = fields.Integer(related='company_id.dobtor_stall_days', readonly=False)
    dobtor_due_soon_days = fields.Integer(related='company_id.dobtor_due_soon_days', readonly=False)


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def _progress_projects(self):
        """待辦屬於哪些專案；規則同 project.project._progress_activity_links()。"""
        activities = self.sudo()
        Project = self.env['project.project'].sudo()
        tasks = self.env['project.task'].sudo().browse(
            [a.res_id for a in activities if a.res_model == 'project.task' and a.res_id]).exists()
        task_projects = {task.id: task.project_id for task in tasks}
        project_ids = set()
        for activity in activities:
            if activity.res_model == 'project.project':
                project_ids.add(activity.res_id)
            else:
                task_id = activity.res_id if activity.res_model == 'project.task' else False
                project_ids.add((task_projects.get(task_id) or activity.project_id).id)
        return Project.browse(sorted(filter(None, project_ids))).exists()

    @api.model
    def _progress_trigger_fields(self):
        """會影響下一步的待辦欄位。完成、取消、延期、還原、併入、改派最後都是 write() 這些欄位。"""
        return {'active', 'done_date', 'cancel_date', 'merged_into_id', 'date_deadline', 'summary',
                'activity_type_id', 'user_id', 'project_id', 'res_model_id', 'res_model', 'res_id', 'target_ref',
                # 提報（有裝服務支援時）：is_helpdesk 由歸屬計算出來
                'is_helpdesk', 'helpdesk_scope'}

    # ===== 專案欄位以文件為準 =====
    # 下一步看文件，依專案分組與權限看 project_id；兩者不一致時，待辦會同時出現在兩個專案。
    # - 掛在任務（任務有專案）或專案上：project_id 一律等於文件的專案，直接改成別的會被改回來。
    # - 換文件：原本的專案是由舊文件帶來的，就換成新文件的，新文件沒有專案就清空；自己填的保留。
    # - 任務換專案：任務與子任務上的待辦（含已完成）跟著走。
    # 原本沒有填專案的不主動補（_project_fill_empty），既有客戶的清單與分組不變。提報有自己的歸屬，不處理。

    @api.model
    def _project_fill_empty(self):
        """專案欄位空白時，要不要也填上文件的專案。"""
        return False

    def _document_projects(self):
        """{待辦 id: 文件的專案 id 或 False}"""
        activities = self.sudo()
        tasks = self.env['project.task'].sudo().browse(
            [a.res_id for a in activities if a.res_model == 'project.task' and a.res_id]).exists()
        projects = {('project.task', task.id): task.project_id.id for task in tasks}
        for activity in activities:
            key = (activity.res_model, activity.res_id)
            if key not in projects:
                project = activity._project_from_res(*key) if all(key) else False
                projects[key] = project.id if project else False
        return {activity.id: projects[activity.res_model, activity.res_id] for activity in activities}

    def _project_set(self, values):
        """values：{待辦 id: 專案 id 或 False}，只寫有變的。"""
        groups = defaultdict(list)
        for activity in self.sudo():
            if activity.id in values and activity.project_id.id != values[activity.id]:
                groups[values[activity.id]].append(activity.id)
        for project_id, ids in groups.items():
            self.browse(ids).sudo().with_context(project_following=True).write({'project_id': project_id})

    def _project_align(self):
        """掛在任務或專案上，專案欄位卻不是文件的專案：改成文件的。"""
        on_project = self.sudo().filtered(lambda a: a.res_model in ('project.task', 'project.project')
                                          and not a._progress_is_report()
                                          and (a.project_id or self._project_fill_empty()))
        on_project._project_set({key: value for key, value in on_project._document_projects().items() if value})

    def _project_follow_document(self, old_projects):
        """文件或文件的專案剛改變。old_projects：{待辦 id: 文件原本的專案 id}。"""
        values = {}
        documents = self._document_projects()
        for activity in self.sudo():
            if activity._progress_is_report():
                continue
            current, new = activity.project_id.id, documents[activity.id]
            if new and (current or self._project_fill_empty()):
                values[activity.id] = new
            elif not new and current and current == old_projects[activity.id]:
                values[activity.id] = False
        self._project_set(values)

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        activities._project_align()
        activities._progress_update(activities._progress_projects())
        return activities

    def write(self, vals):
        if not self._progress_trigger_fields() & vals.keys():
            return super().write(vals)
        # 換專案時新舊都要更新，所以寫入前先記下來
        before = self._progress_projects()
        following = self.env.context.get('project_following')
        moving = not following and {'res_model_id', 'res_model', 'res_id', 'target_ref'} & vals.keys()
        old_projects = self._document_projects() if moving else {}
        # target_ref 會分兩次寫入模型與編號，中間的組合沒有意義，所以裡層不處理，最外層寫完再比對
        result = super(MailActivity, self.with_context(project_following=True) if moving else self).write(vals)
        if moving and 'project_id' not in vals:
            self._project_follow_document(old_projects)
        elif not following and (moving or 'project_id' in vals):
            self._project_align()
        projects = self._progress_projects()
        self._progress_update(before | projects)
        if vals.get('done_date'):
            self.sudo().filtered(lambda a: not a._progress_is_report())._progress_projects()._progress_touch()
        return result

    def unlink(self):
        projects = self._progress_projects()
        result = super().unlink()
        self._progress_update(projects.exists())
        return result

    def _progress_is_report(self):
        return 'is_helpdesk' in self._fields and self.is_helpdesk

    @api.model
    def _progress_update(self, projects):
        projects._queue_progress()
        # 任務的未完成數沒有儲存、也無法宣告對待辦的相依，同一請求後面再讀時要重算
        self.env['project.task'].invalidate_model(['open_activity_count'], flush=False)
