# -*- coding: utf-8 -*-
from datetime import date, datetime

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestSaveTemplate(TransactionCase):
    """把專案的步驟與待辦存成範本。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        groups = 'base.group_user,project.group_project_user'
        cls.manager = new_test_user(cls.env, login='save_manager', email='save_manager@example.com',
                                    tz='Asia/Taipei', groups='base.group_user,project.group_project_manager')
        cls.boss = new_test_user(cls.env, login='save_boss', email='save_boss@example.com', groups=groups)
        cls.helper = new_test_user(cls.env, login='save_helper', email='save_helper@example.com', groups=groups)
        cls.other = new_test_user(cls.env, login='save_other', email='save_other@example.com', groups=groups)
        cls.env.company.resource_calendar_id = cls.env['resource.calendar'].create({
            'name': 'Mon-Fri', 'tz': 'Asia/Taipei', 'company_id': cls.env.company.id})
        cls.env.company.resource_calendar_id.global_leave_ids.unlink()
        cls.type = cls.env['dobtor.project.type'].create({'name': 'Sale'})
        cls.project = cls.env['project.project'].create({
            'name': 'Case', 'project_ref': 'R-001', 'project_type_id': cls.type.id,
            'user_id': cls.boss.id, 'assistant_id': cls.helper.id, 'allow_milestones': True,
            'company_id': cls.env.company.id, 'date_start': '2026-12-21', 'date': '2027-12-31'})
        cls.plan = cls.env['mail.activity.plan'].create({
            'name': 'Existing plan', 'res_model': 'project.task', 'company_id': False,
            'template_ids': [Command.create({'summary': 'E'})]})

    def _step(self, name, start, end, **vals):
        """start／end 為台北日期；沒裝甘特圖時只有截止日。"""
        Task = self.env['project.task']
        at = lambda day, hour: datetime.combine(date.fromisoformat(day), datetime.min.time()).replace(hour=hour)
        vals.update(name=name, project_id=self.project.id, date_deadline=at(end, 9))
        if 'date_start' in Task._fields:
            vals.update(date_start=at(start, 1), date_end=at(end, 9), on_gantt=True)
        return Task.create(vals)

    def _todo(self, task, summary, deadline, user=None, **vals):
        return self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('project.task'), 'res_id': task.id, 'summary': summary,
            'date_deadline': deadline, 'user_id': user.id if user else False, **vals})

    def _save(self, user=None):
        action = self.project.with_user(user or self.manager).action_save_as_template()
        self.assertEqual(action['res_model'], 'dobtor.project.template')
        return self.env['dobtor.project.template'].browse(action['res_id'])

    def test_save(self):
        milestone = self.env['project.milestone'].create({'name': 'Signing', 'project_id': self.project.id})
        first = self._step('Prepare', '2026-12-21', '2026-12-23', description='<p>How to</p>',
                           user_ids=[Command.set(self.helper.ids)], milestone_id=milestone.id)
        self._step('File', '2026-12-28', '2026-12-28', activity_plan_id=self.plan.id)
        self._todo(first, 'Boss', '2026-12-22', self.boss, urgency='urgent')
        done = self._todo(first, 'Helper done', '2026-12-21', self.helper)
        self._todo(first, 'Someone', '2026-12-28', self.other)
        self._todo(first, 'Nobody', '2026-12-23')
        cancelled = self._todo(first, 'Cancelled', '2026-12-23', self.helper)
        done.with_user(self.helper)._action_done()
        cancelled.write({'cancel_date': '2026-12-21 00:00:00', 'active': False})
        self.assertEqual(cancelled.activity_status, 'cancelled')

        template = self._save()
        self.assertIn('Sale', template.name)
        self.assertIn('R-001', template.name)
        self.assertEqual((template.project_type_id, template.is_default), (self.type, False))
        one, two = template.line_ids
        self.assertEqual((one.basis, one.offset_days, one.milestone_name), ('start', 0, 'Signing'))
        self.assertEqual(two.plan_id, self.plan, '已有交辦範本的沿用')
        self.assertEqual(two.basis, 'prev')

        plan = one.plan_id
        self.assertEqual((plan.name, plan.res_model, plan.step_role), ('Prepare', 'project.task', 'assistant'))
        self.assertIn('How to', plan.step_note)
        todos = {t.summary: t for t in plan.template_ids}
        self.assertEqual(set(todos), {'Boss', 'Helper done', 'Someone', 'Nobody'}, '含已完成，不含取消')
        self.assertEqual((todos['Boss'].responsible_type, todos['Boss'].urgency), ('project_manager', 'urgent'))
        self.assertEqual(todos['Helper done'].responsible_type, 'project_assistant')
        self.assertEqual((todos['Someone'].responsible_type, todos['Someone'].responsible_id), ('other', self.other))
        self.assertEqual(todos['Nobody'].responsible_type, 'project_assistant')
        self.assertEqual(set(plan.template_ids.mapped('delay_unit')), {'workdays'})

    def test_dates_with_gantt(self):
        if 'date_start' not in self.env['project.task']._fields:
            self.skipTest('dobtor_project is not installed')
        step = self._step('A', '2026-12-21', '2026-12-25')
        self._step('B', '2026-12-29', '2026-12-30')
        self._step('C', '2026-12-29', '2026-12-31')
        self._todo(step, 'T', '2026-12-28', self.boss)
        a, b, c = self._save().line_ids
        self.assertEqual((a.duration_days, b.duration_days, c.duration_days), (5, 2, 3))
        self.assertEqual((b.basis, b.offset_days), ('prev', 2), '週五完成，隔週二開始＝隔 2 個工作日')
        self.assertEqual((c.basis, c.offset_days), ('start', 6), '和前一步同時進行的從開始日算')
        self.assertEqual(a.plan_id.template_ids.delay_count, 5)

    def test_dates_without_gantt(self):
        """沒有甘特圖：只看截止日；原生 date_end 是結案時間，不可當成預定完成。"""
        if 'date_start' in self.env['project.task']._fields:
            self.skipTest('dobtor_project is installed')
        first = self._step('A', '2026-12-21', '2026-12-23')
        self._step('B', '2026-12-24', '2026-12-28')
        first.date_end = '2027-03-01 00:00:00'
        a, b = self._save().line_ids
        self.assertEqual((a.duration_days, a.basis, a.offset_days), (3, 'start', 0), '從專案開始日起算')
        self.assertEqual((b.duration_days, b.basis, b.offset_days), (3, 'prev', 1))

    def test_no_steps(self):
        with self.assertRaisesRegex(UserError, 'no steps'):
            self._save()

    def test_without_type_and_ref(self):
        self.project.write({'project_type_id': False, 'project_ref': False})
        self._step('A', '2026-12-21', '2026-12-21')
        template = self._save()
        self.assertIn('Case', template.name)
        self.assertFalse(template.project_type_id)

    def test_project_user_cannot_save(self):
        self._step('A', '2026-12-21', '2026-12-21')
        with self.assertRaises(AccessError):
            self._save(self.boss)

    def test_source_project_untouched(self):
        step = self._step('A', '2026-12-21', '2026-12-21')
        todo = self._todo(step, 'T', '2026-12-21', self.boss)
        self._save()
        self.assertFalse(step.activity_plan_id)
        self.assertTrue(todo.active)
