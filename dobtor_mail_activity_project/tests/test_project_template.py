# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestProjectTemplate(TransactionCase):
    """步驟範本與交辦範本的維護。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.manager = new_test_user(
            cls.env, login='tmpl_manager', email='tmpl_manager@example.com',
            groups='base.group_user,project.group_project_manager')
        cls.user = new_test_user(
            cls.env, login='tmpl_user', email='tmpl_user@example.com',
            groups='base.group_user,project.group_project_user')
        cls.type_a, cls.type_b = cls.env['dobtor.project.type'].create([{'name': 'Type A'}, {'name': 'Type B'}])
        cls.plan_1 = cls._plan('Collect', 2)
        cls.plan_2 = cls._plan('File', 1)

    @classmethod
    def _plan(cls, name, todos, **vals):
        return cls.env['mail.activity.plan'].create({
            'name': name, 'res_model': 'project.task', 'company_id': False, **vals,
            'template_ids': [Command.create({'summary': '%s %s' % (name, i)}) for i in range(todos)]})

    def _template(self, **vals):
        return self.env['dobtor.project.template'].with_user(self.manager).create({
            'name': 'Template', 'project_type_id': self.type_a.id,
            'line_ids': [Command.create({'plan_id': self.plan_1.id, 'basis': 'start', 'offset_days': 0}),
                         Command.create({'plan_id': self.plan_2.id})], **vals})

    def test_counts_and_defaults(self):
        template = self._template()
        self.assertEqual((template.step_count, template.todo_count), (2, 3))
        second = template.line_ids[1]
        self.assertEqual((second.basis, second.offset_days, second.duration_days), ('prev', 1, 1))
        self.plan_2.template_ids = [Command.create({'summary': 'New'})]
        template.invalidate_recordset()
        self.assertEqual(template.todo_count, 4, '交辦範本修改後，步驟範本跟著更新')
        self.assertEqual(self.type_a.template_ids, template)

    def test_form_first_step_starts_on_day_zero(self):
        form = Form(self.env['dobtor.project.template'].with_user(self.manager))
        form.name = 'From form'
        with form.line_ids.new() as line:
            line.plan_id = self.plan_1
        with form.line_ids.new() as line:
            line.plan_id = self.plan_2
        template = form.save()
        self.assertEqual(template.line_ids.mapped(lambda l: (l.basis, l.offset_days)), [('start', 0), ('prev', 1)])

    def test_single_default_per_type(self):
        first = self._template(is_default=True)
        with self.assertRaises(ValidationError):
            self._template(name='Second', is_default=True)
        self.assertTrue(self._template(name='Other type', project_type_id=self.type_b.id, is_default=True))
        self.assertTrue(self._template(name='No type', project_type_id=False, is_default=True))
        with self.assertRaises(ValidationError):
            self._template(name='No type 2', project_type_id=False, is_default=True)
        second = self._template(name='Third')
        with self.assertRaises(ValidationError):
            second.is_default = True
        first.is_default = False
        second.is_default = True
        self.assertTrue(second.is_default)

    def test_archived_default(self):
        """停用的預設不佔名額；重新啟用時要再檢查一次。"""
        first = self._template(is_default=True)
        first.active = False
        self._template(name='Second', is_default=True)
        with self.assertRaises(ValidationError):
            first.active = True

    def test_copy(self):
        copied = self._template(is_default=True).copy()
        self.assertFalse(copied.is_default)
        self.assertEqual(copied.step_count, 2)
        self.assertNotEqual(copied.name, 'Template')

    def test_used_plan_cannot_be_deleted(self):
        template = self._template()
        with self.assertRaisesRegex(UserError, 'Template'):
            self.plan_1.with_user(self.manager).unlink()
        template.active = False
        with self.assertRaises(UserError, msg='停用的範本仍然引用它'):
            self.plan_1.with_user(self.manager).unlink()
        template.with_user(self.manager).unlink()
        self.plan_1.invalidate_recordset()
        self.assertTrue(self.plan_1.with_user(self.manager).unlink())

    def test_used_in(self):
        template = self._template()
        other = self._template(name='Other', line_ids=[Command.create({'plan_id': self.plan_1.id}),
                                                       Command.create({'plan_id': self.plan_1.id})])
        self.assertEqual(self.plan_1.project_template_ids, template | other, '同一份範本用兩次只列一次')
        self.assertEqual(self.plan_2.project_template_ids, template)
        self.assertFalse(self._plan('Unused', 0).project_template_ids)

    def test_only_task_plans(self):
        project_plan = self.env['mail.activity.plan'].create({'name': 'P', 'res_model': 'project.project'})
        with self.assertRaises(ValidationError):
            self._template(line_ids=[Command.create({'plan_id': project_plan.id})])
        self._template()
        with self.assertRaises(ValidationError):
            self.plan_1.res_model = 'project.project'

    def test_access(self):
        template = self._template()
        self.assertEqual(template.with_user(self.user).line_ids.mapped('plan_id.name'), ['Collect', 'File'])
        with self.assertRaises(AccessError):
            template.with_user(self.user).name = 'X'
        with self.assertRaises(AccessError):
            template.line_ids[0].with_user(self.user).offset_days = 5
        with self.assertRaises(AccessError):
            self.env['dobtor.project.template'].with_user(self.user).create({'name': 'X'})

    def test_todo_template_form(self):
        """從「交辦範本」畫面新增：預設工作天、步驟開始後、協辦。"""
        view = 'dobtor_mail_activity_project.activity_plan_view_form_step'
        form = Form(self.env['mail.activity.plan'].with_user(self.manager).with_context(
            default_res_model='project.task'), view=view)
        form.name = 'Prepare'
        form.step_role = 'assistant'
        form.duration_days = 3
        with form.template_ids.new() as line:
            line.summary = 'Call'
            line.delay_count = 2
            line.urgency = 'urgent'
        plan = form.save()
        todo = plan.template_ids
        self.assertEqual(
            (plan.res_model, todo.responsible_type, todo.delay_unit, todo.delay_from, todo.urgency),
            ('project.task', 'project_assistant', 'workdays', 'after_plan_date', 'urgent'))
        self.assertTrue(todo.activity_type_id)

    def test_button_availability(self):
        self.env['dobtor.project.template'].search([]).active = False
        project = self.env['project.project'].create({'name': 'P', 'project_type_id': self.type_b.id})
        self.assertFalse(project.step_template_available, '沒有範本時不出現')
        self._template()
        project.invalidate_recordset()
        self.assertFalse(project.step_template_available, '別的類型的範本不算')
        project.project_type_id = self.type_a
        self.assertTrue(project.step_template_available)
        self._template(name='General', project_type_id=False)
        project.project_type_id = False
        self.assertTrue(project.step_template_available)
