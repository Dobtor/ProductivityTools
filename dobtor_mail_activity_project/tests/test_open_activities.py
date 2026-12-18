# -*- coding: utf-8 -*-
from lxml import etree

from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestOpenActivities(TransactionCase):
    """任務的未完成待辦數，與清單直接新增待辦。以一般專案使用者執行。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, 'open_todo_user', groups='base.group_user,project.group_project_user',
                                 email='open_todo_user@example.com')
        cls.partner = cls.env['res.partner'].create({'name': 'Client'})
        cls.project = cls.env['project.project'].create({'name': 'P', 'partner_id': cls.partner.id})
        Task = cls.env['project.task']
        cls.parent = Task.create({'name': '1', 'project_id': cls.project.id})
        cls.child = Task.create({'name': '1.1', 'project_id': cls.project.id, 'parent_id': cls.parent.id})
        cls.grandchild = Task.create({'name': '1.1.1', 'project_id': cls.project.id, 'parent_id': cls.child.id})
        cls.other = Task.create({'name': '2', 'project_id': cls.project.id})
        cls.tasks = (cls.parent | cls.child | cls.grandchild | cls.other).with_user(cls.user)

    def _todo(self, task, summary='T', **vals):
        return self.env['mail.activity'].with_user(self.user).create({
            'res_model_id': self.env['ir.model']._get_id('project.task'), 'res_id': task.id,
            'summary': summary, 'user_id': self.user.id, **vals})

    def _counts(self):
        self.tasks.invalidate_recordset()
        return self.tasks.mapped('open_activity_count')

    def _finish(self, activity):
        self.env['mail.activity.done.wizard'].with_user(self.user).create({
            'activity_id': activity.id}).action_done()

    def test_count_drops_when_done(self):
        self.assertEqual(self._counts(), [0, 0, 0, 0])
        first = self._todo(self.parent)
        self._todo(self.grandchild)
        self._todo(self.other)
        self.assertEqual(self._counts(), [2, 1, 1, 1], '上層含子任務的待辦')
        self._finish(first)
        self.assertEqual(self._counts(), [1, 1, 1, 1])
        self.assertEqual(self.tasks[0].related_activity_count, 2, '相關待辦數仍含已完成的')

    def test_cancelled_merged_restored(self):
        keep, cancelled, merged = (self._todo(self.parent, s) for s in 'ABC')
        cancelled._action_cancel(feedback='x')
        merged.action_merge(keep)
        self.assertEqual(self._counts()[0], 1)
        cancelled.action_restore()
        self.assertEqual(self._counts()[0], 2)
        merged.action_unmerge()
        self.assertEqual(self._counts()[0], 3)

    def test_reports_are_not_counted(self):
        if 'is_helpdesk' not in self.env['mail.activity']._fields:
            self.skipTest('dobtor_helpdesk is not installed')
        report = self._todo(self.parent)
        self.assertEqual(self._counts()[0], 1)
        self.env.cr.execute('UPDATE mail_activity SET is_helpdesk = true WHERE id = %s', [report.id])
        report.invalidate_recordset()
        self.assertEqual(self._counts()[0], 0)

    def test_count_is_batched(self):
        many = self.env['project.task'].create([
            {'name': str(i), 'project_id': self.project.id} for i in range(60)]).with_user(self.user)
        for task in many:
            self._todo(task)
        self.env.flush_all()

        def queries(records):
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            self.assertEqual(records.mapped('open_activity_count'), [1] * len(records))
            return self.env.cr.sql_log_count - before
        queries(many)  # 暖快取
        self.assertLessEqual(queries(many), queries(many[:2]) + 2, '查詢數不隨任務數增加')

    def test_add_from_list(self):
        action = self.tasks[0].action_create_activity_on_selection()
        self.assertEqual(action['context']['active_ids'], self.parent.ids)
        selected = self.tasks[0] | self.tasks[3]
        action = selected.action_create_activity_on_selection()
        wizard = self.env['mail.activity.create.wizard'].with_user(self.user).with_context(
            **action['context']).create({'summary': 'Both', 'activity_user_id': self.user.id})
        wizard.action_create_todo()
        self.assertEqual(self._counts(), [1, 0, 0, 1], '勾選的每個任務各一件，沒勾選的沒有')

    def test_list_is_unchanged_by_default(self):
        arch = etree.fromstring(self.env['project.task'].get_view(
            self.env.ref('project.view_task_tree2').id, 'list')['arch'])
        self.assertEqual(arch.xpath("//field[@name='open_activity_count']/@optional"), ['hide'])
        self.assertEqual(len(arch.xpath('/list/header')), 1, '多個 header 時只有最後一個會顯示')
        self.assertFalse(arch.xpath("/list/header/button[@display='always']"), '沒勾選任務時不出現按鈕')
