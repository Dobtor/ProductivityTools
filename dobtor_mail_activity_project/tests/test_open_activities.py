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

    def test_add_button_is_for_project_users(self):
        employee = new_test_user(self.env, 'open_todo_employee', groups='base.group_user', email='ote@example.com')
        view_id = self.env.ref('project.view_task_tree2').id

        def button(user):
            arch = self.env['project.task'].with_user(user).get_view(view_id, 'list')['arch']
            return bool(etree.fromstring(arch).xpath("//button[@name='action_create_activity_on_selection']"))
        self.assertTrue(button(self.user))
        self.assertFalse(button(employee), '一般員工的任務清單不變')


@tagged('post_install', '-at_install')
class TestAddTodoAcrossProjects(TransactionCase):
    """任務清單勾選多筆「新增待辦」：任務可能屬於不同專案、不同客戶。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='across_user', email='across_user@example.com',
                                 groups='base.group_user,project.group_project_user')
        cls.clients = cls.env['res.partner'].create([{'name': 'Client A'}, {'name': 'Client B'}])
        cls.projects = cls.env['project.project'].create([
            {'name': 'A', 'partner_id': cls.clients[0].id}, {'name': 'B', 'partner_id': cls.clients[1].id}])
        cls.tasks = cls.env['project.task'].create([
            {'name': 'a1', 'project_id': cls.projects[0].id}, {'name': 'b1', 'project_id': cls.projects[1].id},
            {'name': 'b2', 'project_id': cls.projects[1].id}]).with_user(cls.user)

    def _create(self, tasks, **vals):
        action = tasks.action_create_activity_on_selection()
        Wizard = self.env['mail.activity.create.wizard'].with_user(self.user).with_context(**action['context'])
        spec = {name: {} for name in ('summary', 'activity_user_id', 'project_id', 'partner_id', 'res_id', 'res_ids',
                                      'res_model', 'res_known', 'activity_type_id', 'date_deadline', 'urgency')}
        # 和網頁端一樣先跑一次 onchange，擴充模組會在這裡帶入專案
        values = Wizard.onchange({}, [], spec)['value']
        values = {name: value['id'] if isinstance(value, dict) else value for name, value in values.items()
                  if name in ('project_id', 'partner_id', 'activity_type_id', 'date_deadline', 'urgency', 'res_known')}
        wizard = Wizard.create({**values, 'summary': 'X', 'activity_user_id': self.user.id, **vals})
        wizard.action_create_todo()
        return {task: self.env['mail.activity'].search(
            [('res_model', '=', 'project.task'), ('res_id', '=', task.id)]) for task in tasks}

    def test_each_todo_keeps_its_own_project(self):
        # 使用者關注這些專案時，核心整批加跟隨者會出現 list.remove(x)
        self.projects.message_subscribe(self.user.partner_id.ids)
        created = self._create(self.tasks)
        for task, todo in created.items():
            self.assertEqual(len(todo), 1, task.name)
            self.assertEqual((todo.summary, todo.user_id), ('X', self.user))
            self.assertEqual(todo.project_id, task.project_id, task.name)
            self.assertEqual(todo.partner_id, task.project_id.partner_id, task.name)
            if 'helpdesk_scope' in todo._fields:
                self.assertEqual(todo.helpdesk_scope, 'project', '歸屬與單筆建立時相同')

    def test_project_filled_by_wizard(self):
        """視窗帶入或選了第一個專案，也不可套到別的專案的任務。"""
        created = self._create(self.tasks, project_id=self.projects[0].id)
        for task, todo in created.items():
            self.assertEqual(todo.project_id, task.project_id, task.name)

    def test_chosen_values_apply_to_all(self):
        partner = self.env['res.partner'].create({'name': 'Chosen'})
        created = self._create(self.tasks, partner_id=partner.id, urgency='urgent', date_deadline='2031-01-02')
        for todo in created.values():
            self.assertEqual((todo.partner_id, todo.urgency, str(todo.date_deadline)), (partner, 'urgent', '2031-01-02'))

    def test_one_project(self):
        created = self._create(self.tasks[1] | self.tasks[2])
        self.assertEqual([len(todo) for todo in created.values()], [1, 1])
        self.assertEqual({todo.partner_id for todo in created.values()}, {self.clients[1]})

    def test_wizard_shows_the_tasks(self):
        action = self.tasks.action_create_activity_on_selection()
        wizard = self.env['mail.activity.create.wizard'].with_user(self.user).with_context(**action['context']).create({})
        self.assertTrue(wizard.res_known)
        for task in self.tasks:
            self.assertIn(task.name, wizard.res_display)
