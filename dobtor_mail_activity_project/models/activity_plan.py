# -*- coding: utf-8 -*-
"""原生活動計畫擴充成「交辦範本」：負責角色、工作日、緊急程度。"""
from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.addons.resource.models.utils import Intervals
from odoo.tools import is_html_empty
from odoo.tools.misc import format_date

# 交辦範本的角色 → project._step_role_user() 的角色
ROLE_BY_RESPONSIBLE = {'project_manager': 'manager', 'project_assistant': 'assistant'}


class MailActivityPlan(models.Model):
    _inherit = 'mail.activity.plan'

    step_role = fields.Selection([
        ('manager', 'Project Manager'),
        ('assistant', 'Project Assistant'),
    ], string='Step Assignee', help='Who is in charge of the step created from this template.')
    duration_days = fields.Integer(
        string='Working Days', default=1, help='Number of working days needed to complete the step.')
    step_note = fields.Html(string='Instructions', help='Copied to the task description.')

    _sql_constraints = [
        ('check_duration_days', 'CHECK(duration_days IS NULL OR duration_days >= 0)',
         'The number of working days cannot be negative.'),
    ]


class MailActivityPlanTemplate(models.Model):
    _inherit = 'mail.activity.plan.template'

    responsible_type = fields.Selection(selection_add=[
        ('project_manager', 'Project Manager'),
        ('project_assistant', 'Project Assistant'),
    ], ondelete={'project_manager': 'set default', 'project_assistant': 'set default'})
    delay_unit = fields.Selection(selection_add=[
        ('workdays', 'working days'),
    ], ondelete={'workdays': 'set default'})
    urgency = fields.Selection([
        ('urgent', 'Urgent'),
        ('standard', 'Standard'),
        ('flexible', 'Flexible'),
    ], string='Urgency', default='standard')

    def _get_date_deadline(self, base_date=False):
        self.ensure_one()
        if self.delay_unit != 'workdays':
            return super()._get_date_deadline(base_date)
        sign = 1 if self.delay_from == 'after_plan_date' else -1
        Project = self.env['project.project']
        if self.company_id:
            Project = Project.with_company(self.company_id)
        return Project._workday_add(base_date or fields.Date.context_today(self), sign * self.delay_count)

    def _determine_responsible(self, on_demand_responsible, applied_on_record):
        """專案角色：文件對不到專案、或專案沒設該角色時為「未指派」，不回報錯誤（不擋下套用）。"""
        self.ensure_one()
        role = ROLE_BY_RESPONSIBLE.get(self.responsible_type)
        if not role:
            return super()._determine_responsible(on_demand_responsible, applied_on_record)
        if applied_on_record._name == 'project.task':
            project = applied_on_record.project_id
        else:
            project = self.env['mail.activity']._project_from_res(applied_on_record._name, applied_on_record.id)
        return {
            'responsible': project._step_role_user(role) if project else self.env['res.users'],
            'error': False,
        }

    def _prepare_plan_activity_values(self, record, responsible, date_deadline):
        """由計畫明細建立待辦的值。不走 activity_schedule()：它會把沒有負責人的改成目前使用者。"""
        self.ensure_one()
        return {
            'activity_type_id': self.activity_type_id.id,
            'summary': self.summary or self.activity_type_id.summary,
            'note': self.activity_type_id.default_note if is_html_empty(self.note) else self.note,
            'automated': False,
            'user_id': responsible.id,
            'date_deadline': date_deadline,
            'urgency': self.urgency or 'standard',
            'res_model_id': self.env['ir.model']._get_id(record._name),
            'res_id': record.id,
        }


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _create_each(self, vals_list):
        """逐件建立同一份文件上的多件待辦。

        2025-06 之前的 Odoo 18（正式站是 20250428）批次建立時，同一份文件、同一個負責人有兩件以上，
        會把同一個追蹤者新增兩次而失敗（mail_followers 唯一約束），整個套用都不能用。
        """
        return self.browse().union(*(self.create(vals) for vals in vals_list))


class MailActivitySchedule(models.TransientModel):
    _inherit = 'mail.activity.schedule'

    def action_schedule_plan(self):
        """用到專案角色或緊急程度的計畫才走這裡；其他計畫完全照原生，結果不變。"""
        templates = self._plan_filter_activity_templates_to_schedule()
        if not templates.filtered(
                lambda t: t.responsible_type in ROLE_BY_RESPONSIBLE or (t.urgency or 'standard') != 'standard'):
            return super().action_schedule_plan()

        applied_on = self._get_applied_on_records()
        Activity = self.env['mail.activity']
        for record in applied_on:
            vals_list, lines = [], []
            for template in templates:
                responsible = template._determine_responsible(self.plan_on_demand_user_id, record)['responsible']
                deadline = template._get_date_deadline(self.plan_date)
                vals_list.append(template._prepare_plan_activity_values(record, responsible, deadline))
                lines.append(Markup('<li>%s</li>') % _(
                    '%(activity)s, assigned to %(name)s, due on the %(deadline)s',
                    activity=template.summary or template.activity_type_id.name,
                    name=responsible.name or _('Unassigned'),
                    deadline=format_date(self.env, deadline)))
            Activity._create_each(vals_list)
            record.message_post(body=_('The plan "%(plan_name)s" has been started', plan_name=self.plan_id.name)
                                + Markup('<ul>%s</ul>') % Markup().join(lines))

        if len(applied_on) == 1:
            return {'type': 'ir.actions.client', 'tag': 'soft_reload'}
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'name': _('Launch Plans'),
            'view_mode': 'list,form',
            'target': 'current',
            'domain': [('id', 'in', applied_on.ids)],
        }


class ProjectProject(models.Model):
    _inherit = 'project.project'

    def _step_role_user(self, role):
        """步驟角色對應的人；沒設定回傳空的 res.users（＝未指派）。"""
        field = {'manager': 'user_id', 'assistant': 'assistant_id'}.get(role)
        return self[field] if field in self._fields else self.env['res.users']

    # ===== 工作日 =====

    def _workday_off_days(self, start, end):
        """start～end（含）之間的非工作日：週末、公司行事曆不上班的日子、休假日。

        休假存 UTC，上班時段與休假都換算到使用者時區再比對，避免差一天。
        只請掉半天以內的仍算工作日。可在空的 recordset 上呼叫（用目前公司）。
        """
        company = self.company_id[:1] or self.env.company
        calendar = company.resource_calendar_id.sudo()
        tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or calendar.tz or 'UTC')
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        start_dt = tz.localize(datetime.combine(start, time.min))
        end_dt = tz.localize(datetime.combine(end, time.max))

        worked = Intervals()
        if calendar and not calendar.flexible_hours:
            worked = calendar._attendance_intervals_batch(start_dt, end_dt, tz=tz)[False]
        if not worked or not calendar.attendance_ids.filtered(lambda a: int(a.dayofweek) < 5):
            # 彈性工時或平日沒有設定時段的行事曆：只看週末與休假日
            worked = Intervals([(tz.localize(datetime.combine(d, time(9))), tz.localize(datetime.combine(d, time(18))),
                                 calendar) for d in days if d.weekday() < 5])
        leaves = calendar._leave_intervals_batch(start_dt, end_dt, tz=tz)[False] if calendar else Intervals()

        def per_day(intervals):
            totals = defaultdict(timedelta)
            for begin, finish, _rec in intervals:
                totals[begin.date()] += finish - begin
            return totals

        total, left = per_day(worked), per_day(worked - leaves)
        return {d for d in days if d.weekday() > 4 or d not in total or left[d] * 2 < total[d]}

    def _workday_add(self, day, count=0):
        """day 起算第 count 個工作日（負數往前）。day 不是工作日時，先順延到下一個工作日再算。"""
        day = fields.Date.context_today(self, day) if isinstance(day, datetime) else fields.Date.to_date(day)
        day = self._workday_walk(day, 0, 1)
        return self._workday_walk(day, abs(count), -1 if count < 0 else 1) if count else day

    def _workday_walk(self, day, count, sign):
        step, span = timedelta(days=sign), timedelta(days=62)
        low = high = None
        off = set()
        # 上限只防行事曆被設成長年休假時無止盡地找
        for _i in range(count * 7 + 1100):
            if low is None or not low <= day <= high:
                low, high = (day, day + span) if sign > 0 else (day - span, day)
                off = self._workday_off_days(low, high)
            if day not in off:
                if not count:
                    break
                count -= 1
            day += step
        return day

    def _workday_diff(self, start, end):
        """start 到 end 之間隔幾個工作日（_workday_add 的反運算）；end 較早時為 0。"""
        if end <= start:
            return 0
        off = self._workday_off_days(start, end)
        return sum(1 for i in range(1, (end - start).days + 1) if start + timedelta(days=i) not in off)
