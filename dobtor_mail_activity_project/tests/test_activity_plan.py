# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

from odoo import Command, fields
from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.misc import format_date


@tagged('post_install', '-at_install')
class TestActivityPlan(TransactionCase):
    """活動計畫擴充：專案角色、工作日、緊急程度；舊計畫的套用結果不可改變。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.user = new_test_user(
            cls.env, login='plan_user', email='plan_user@example.com', tz='Asia/Taipei',
            groups='base.group_user,project.group_project_user')
        cls.boss = new_test_user(
            cls.env, login='plan_boss', email='plan_boss@example.com', tz='Asia/Taipei',
            groups='base.group_user,project.group_project_user')
        cls.project = cls.env['project.project'].create({
            'name': 'P', 'user_id': cls.boss.id, 'company_id': cls.env.company.id,
            'privacy_visibility': 'employees'})
        cls.task = cls.env['project.task'].create({'name': 'T', 'project_id': cls.project.id})
        # 沿用示範資料的行事曆時段會讓測試依賴資料，改用自己的
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Mon-Fri', 'tz': 'Europe/Brussels', 'company_id': cls.env.company.id})
        cls.calendar.global_leave_ids.unlink()
        cls.env.company.resource_calendar_id = cls.calendar
        cls.todo = cls.env.ref('mail.mail_activity_data_todo')

    def _leave(self, start, end):
        return self.env['resource.calendar.leaves'].create({
            'name': 'Holiday', 'calendar_id': self.calendar.id, 'company_id': self.env.company.id,
            'date_from': start, 'date_to': end})

    def _holiday(self, day):
        """台北時間的整天，存成 UTC。"""
        start = datetime.combine(day, datetime.min.time()) - timedelta(hours=8)
        return self._leave(start, start + timedelta(hours=23, minutes=59, seconds=59))

    def _plan(self, *templates, **vals):
        return self.env['mail.activity.plan'].create({
            'name': 'Plan', 'res_model': 'project.task', 'company_id': False, **vals,
            'template_ids': [Command.create({'activity_type_id': self.todo.id, **t}) for t in templates]})

    def _schedule(self, plan, record=None, user=None, plan_date='2026-12-21'):
        record = record or self.task
        form = Form(self.env['mail.activity.schedule'].with_user(user or self.user).with_context(
            active_model=record._name, active_id=record.id, active_ids=record.ids, plan_mode=True))
        form.plan_id = plan
        form.plan_date = plan_date
        before = self.env['mail.activity'].search([])
        form.save().action_schedule_plan()
        return (self.env['mail.activity'].search([]) - before).sorted('id')

    def _add(self, day, count=0, user=None):
        return self.project.with_user(user or self.user)._workday_add(fields.Date.to_date(day), count)

    # ===== 工作日 =====

    def test_workday_weekend(self):
        self.assertEqual(self._add('2026-12-18'), date(2026, 12, 18), '週五本身就是工作日')
        self.assertEqual(self._add('2026-12-18', 1), date(2026, 12, 21), '週五的下一個工作日是週一')
        self.assertEqual(self._add('2026-12-19'), date(2026, 12, 21), '週六順延到週一')
        self.assertEqual(self._add('2026-12-21', -1), date(2026, 12, 18))
        self.assertEqual(self._add('2026-12-19', -1), date(2026, 12, 18))

    def test_workday_across_new_year(self):
        """規格的例子：12/22 起 10 個工作天到 1/6，跳過 12/25 與 1/1。"""
        self.assertEqual(self._add('2026-12-22', 9), date(2027, 1, 4), '沒有休假日時')
        self._holiday(date(2026, 12, 25))
        self._holiday(date(2027, 1, 1))
        self.assertEqual(self._add('2026-12-22', 9), date(2027, 1, 6))
        self.assertEqual(self._add('2027-01-06', -9), date(2026, 12, 22))
        self.assertEqual(
            self.project.with_user(self.user)._workday_diff(date(2026, 12, 22), date(2027, 1, 6)), 9)
        self.assertEqual(self._add('2026-12-25'), date(2026, 12, 28), '起始日剛好是休假日')

    def test_workday_holiday_uses_user_timezone(self):
        """台北 12/25 整天＝UTC 12/24 16:00～12/25 15:59；不可把 12/24 當成休假。"""
        self._holiday(date(2026, 12, 25))
        self.assertEqual(self._add('2026-12-24'), date(2026, 12, 24))
        self.assertEqual(self._add('2026-12-24', 1), date(2026, 12, 28))

    def test_workday_long_and_partial_leave(self):
        self._leave('2026-02-15 16:00:00', '2026-02-20 15:59:59')  # 春節 2/16～2/20
        self.assertEqual(self._add('2026-02-13', 1), date(2026, 2, 23))
        self._leave('2026-03-03 05:00:00', '2026-03-03 09:00:00')  # 下午半天
        self.assertEqual(self._add('2026-03-03'), date(2026, 3, 3), '半天休假仍算工作日')

    def test_workday_office_hours_leave(self):
        """只填上班時段的休假日也算整天休假。"""
        self._leave('2026-03-04 00:00:00', '2026-03-04 09:00:00')  # 台北 08:00～17:00
        self.assertEqual(self._add('2026-03-04'), date(2026, 3, 5))

    def test_workday_ignores_personal_and_other_calendar_leave(self):
        other = self.calendar.copy()
        resource = self.env['resource.resource'].create({'name': 'R', 'calendar_id': self.calendar.id})
        Leaves = self.env['resource.calendar.leaves']
        times = {'date_from': '2026-03-04 00:00:00', 'date_to': '2026-03-04 12:00:00'}
        Leaves.create({'name': 'Other', 'calendar_id': other.id, **times})
        Leaves.create({'name': 'Mine', 'calendar_id': self.calendar.id, 'resource_id': resource.id, **times})
        self.assertEqual(self._add('2026-03-04'), date(2026, 3, 4))

    def test_workday_without_usable_calendar(self):
        self.calendar.attendance_ids.unlink()
        self._holiday(date(2026, 12, 25))
        self.assertEqual(self._add('2026-12-24', 1), date(2026, 12, 28))
        self.env.company.resource_calendar_id = False
        self.assertEqual(self._add('2026-12-25', 1), date(2026, 12, 28))

    def test_workday_empty_project(self):
        self._holiday(date(2026, 12, 25))
        self.assertEqual(
            self.env['project.project'].with_user(self.user)._workday_add(date(2026, 12, 24), 1), date(2026, 12, 28))

    # ===== 舊計畫：結果與改版前相同 =====

    def test_old_plan_unchanged(self):
        self._holiday(date(2026, 12, 25))
        plan = self._plan(
            {'summary': 'A', 'responsible_type': 'on_demand', 'delay_count': 4, 'delay_from': 'after_plan_date'},
            {'summary': 'B', 'responsible_type': 'other', 'responsible_id': self.boss.id, 'delay_count': 2,
             'delay_from': 'before_plan_date'},
            {'summary': 'C', 'responsible_type': 'on_demand', 'delay_count': 1, 'delay_unit': 'months',
             'delay_from': 'after_plan_date'})
        a, b, c = self._schedule(plan)
        self.assertEqual(a.date_deadline, date(2026, 12, 25), '日曆天不避開休假日')
        self.assertEqual(b.date_deadline, date(2026, 12, 19), '日曆天不避開週末')
        self.assertEqual(c.date_deadline, date(2027, 1, 21))
        self.assertEqual((a.user_id, b.user_id, c.user_id), (self.user, self.boss, self.user))
        self.assertEqual(set((a | b | c).mapped('urgency')), {'standard'})
        self.assertIn('Plan', self.task.message_ids[:1].body)

    def test_old_plan_still_requires_on_demand_user(self):
        plan = self._plan({'summary': 'A', 'responsible_type': 'on_demand'})
        result = plan.template_ids._determine_responsible(self.env['res.users'], self.task)
        self.assertTrue(result['error'], '原生的檢查仍在')

    def test_new_fields_default(self):
        plan = self._plan({'summary': 'A'})
        self.assertEqual((plan.step_role, plan.duration_days, bool(plan.step_note)), (False, 1, False))
        self.assertEqual(plan.template_ids.urgency, 'standard')
        self.assertEqual(plan.template_ids.delay_unit, 'days')

    # ===== 新選項，經由原生精靈套用 =====

    def test_native_wizard_with_project_roles(self):
        self._holiday(date(2026, 12, 25))
        plan = self._plan(
            {'summary': 'M', 'responsible_type': 'project_manager', 'urgency': 'urgent',
             'delay_count': 4, 'delay_unit': 'workdays', 'delay_from': 'after_plan_date'},
            {'summary': 'A', 'responsible_type': 'project_assistant', 'urgency': 'flexible'},
            {'summary': 'D', 'responsible_type': 'on_demand'})
        m, a, d = self._schedule(plan)
        self.assertEqual((m.user_id, m.urgency, m.date_deadline), (self.boss, 'urgent', date(2026, 12, 28)))
        assistant = self.project.assistant_id if 'assistant_id' in self.project._fields else self.env['res.users']
        self.assertEqual((a.user_id, a.urgency), (assistant, 'flexible'))
        self.assertFalse(a.user_id, '沒設協辦＝未指派，不可變成按按鈕的人')
        self.assertEqual((d.user_id, d.urgency), (self.user, 'standard'))
        self.assertEqual((m | a | d).mapped('res_id'), [self.task.id] * 3)
        self.assertIn('Unassigned', self.task.message_ids[:1].body)

    def test_assistant_role(self):
        if 'assistant_id' not in self.project._fields:
            self.skipTest('project.project.assistant_id not available yet')
        self.project.assistant_id = self.user
        activity = self._schedule(self._plan({'summary': 'A', 'responsible_type': 'project_assistant'}), user=self.boss)
        self.assertEqual(activity.user_id, self.user)

    def test_role_without_manager_or_project_is_unassigned(self):
        plan = self._plan({'summary': 'M', 'responsible_type': 'project_manager'})
        self.project.user_id = False
        self.assertFalse(self._schedule(plan).user_id)
        self.assertEqual(self._schedule(plan, user=self.boss).res_id, self.task.id)
        private = self.env['project.task'].with_user(self.user).create({'name': 'Private', 'project_id': False})
        self.assertFalse(self._schedule(plan, record=private).user_id)

    def test_role_on_project_plan(self):
        plan = self._plan({'summary': 'M', 'responsible_type': 'project_manager'}, res_model='project.project')
        self.assertEqual(self._schedule(plan, record=self.project, user=self.env.user).user_id, self.boss)

    def test_urgency_only(self):
        plan = self._plan({'summary': 'U', 'responsible_type': 'other', 'responsible_id': self.boss.id,
                           'urgency': 'urgent'})
        activity = self._schedule(plan)
        self.assertEqual((activity.user_id, activity.urgency), (self.boss, 'urgent'))

    def test_native_wizard_batch(self):
        other = self.env['project.task'].create({
            'name': 'T2', 'project_id': self.env['project.project'].create({
                'name': 'P2', 'user_id': self.user.id, 'company_id': self.env.company.id}).id})
        plan = self._plan({'summary': 'M', 'responsible_type': 'project_manager'})
        tasks = self.task | other
        wizard = self.env['mail.activity.schedule'].with_context(
            active_model='project.task', active_ids=tasks.ids, active_id=self.task.id,
        ).create({'plan_id': plan.id, 'plan_date': '2026-12-21'})
        action = wizard.action_schedule_plan()
        self.assertEqual(action['domain'], [('id', 'in', tasks.ids)])
        self.assertEqual(self.task.activity_ids.user_id, self.boss)
        self.assertEqual(other.activity_ids.user_id, self.user)

    def test_summary_preview(self):
        plan = self._plan({'summary': 'W', 'delay_count': 1, 'delay_unit': 'workdays', 'delay_from': 'after_plan_date'})
        wizard = self.env['mail.activity.schedule'].with_context(
            active_model='project.task', active_id=self.task.id, active_ids=self.task.ids,
        ).create({'plan_id': plan.id, 'plan_date': '2026-12-18'})
        self.assertIn(format_date(self.env, date(2026, 12, 21)), wizard.plan_summary)
