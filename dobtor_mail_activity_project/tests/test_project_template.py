# -*- coding: utf-8 -*-
import json

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged

SECRET = 'SECRET-001'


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


    def test_templates_shared_within_a_category(self):
        """細分的類型沒有自己的範本時，用同分類的；沒有分類的類型不會互相看到。"""
        Category = self.env['dobtor.project.type.category'].with_user(self.manager)
        sale = Category.create({'code': 'A', 'name': 'Sale', 'sequence': 1})
        general = self._template(name='General', project_type_id=False)
        own = self._template(name='Own', is_default=True)
        (self.type_a | self.type_b).category_id = sale
        type_c = self.env['dobtor.project.type'].create({'name': 'Type C', 'category_id': sale.id})
        lonely = self.env['dobtor.project.type'].create({'name': 'Lonely'})
        self.assertEqual(type_c._available_templates(), own | general)
        self.assertEqual(type_c._available_templates()[:1], own, '同分類的預設排最前面')
        self.assertEqual(lonely._available_templates(), general, '沒有分類只看自己與通用的')
        b_own = self._template(name='B own', project_type_id=self.type_b.id)
        self.assertEqual(self.type_b._available_templates()[:1], b_own, '自己的優先於同分類的')
        project = self.env['project.project'].create({'name': 'P', 'project_type_id': type_c.id})
        self.assertTrue(project.step_template_available)
        wizard = self.env['dobtor.project.template.apply'].browse(project.action_apply_project_template()['res_id'])
        self.assertEqual(wizard.template_id, own)
        self.assertEqual(set(wizard.available_template_ids.ids), set((own | general | b_own).ids))
        # 分類在畫面上維護：改代碼、名稱，類型與專案跟著變
        self.assertEqual((sale.display_name, type_c.group_name), ('A Sale', 'A Sale'))
        self.assertIn(type_c.id, [row[0] for row in self.env['dobtor.project.type'].name_search('A Sale', limit=10)])
        self.assertEqual(self.env['project.project'].search([('project_type_category_id', '=', sale.id)]), project)
        sale.write({'code': 'S', 'name': 'Sales'})
        self.assertEqual(type_c.group_name, 'S Sales')
        self.assertEqual(sale.type_count, 3)
        moved = Category.create({'code': 'B', 'name': 'Other', 'sequence': 0})
        type_c.category_id = moved
        self.assertEqual(project.project_type_category_id, moved)
        self.assertEqual(type_c._available_templates()[:1], general, '換到沒有範本的分類只剩通用的')
        with self.assertRaises(Exception), self.env.cr.savepoint():
            Category.create({'code': 'S', 'name': 'Duplicate'})


@tagged('post_install', '-at_install')
class TestWizardAccess(TransactionCase):
    """套用視窗不可讀出看不到的專案；同一個視窗執行兩次不重複建立。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = 'base.group_user,project.group_project_user'
        cls.member = new_test_user(cls.env, login='wa_member', email='wa_member@example.com', groups=groups)
        cls.outsider = new_test_user(cls.env, login='wa_outsider', email='wa_outsider@example.com', groups=groups)
        cls.employee = new_test_user(cls.env, login='wa_employee', email='wa_employee@example.com', groups='base.group_user')
        cls.plan = cls.env['mail.activity.plan'].create({
            'name': 'Visible plan', 'res_model': 'project.task', 'company_id': False, 'step_role': 'manager',
            'template_ids': [Command.create({'summary': summary, 'responsible_type': 'project_manager'})
                             for summary in ('One', 'Two')]})
        cls.template = cls.env['dobtor.project.template'].create({
            'name': 'T', 'is_default': True, 'line_ids': [Command.create({'plan_id': cls.plan.id})]})
        cls.secret_type = cls.env['dobtor.project.type'].create({'name': 'SECRET-TYPE'})
        cls.secret = cls.env['project.project'].create({
            'name': 'SECRET-NAME', 'project_ref': SECRET, 'privacy_visibility': 'followers',
            'project_type_id': cls.secret_type.id, 'user_id': cls.member.id, 'date_start': '2031-03-04', 'date': '2031-12-31'})
        cls.secret.message_subscribe(cls.member.partner_id.ids)
        cls.step = cls.env['project.task'].create({
            'name': 'SECRET-STEP', 'project_id': cls.secret.id, 'activity_plan_id': cls.plan.id,
            'user_ids': [Command.set(cls.member.ids)], 'date_deadline': '2031-04-05 09:00:00'})
        cls.open_project = cls.env['project.project'].create({
            'name': 'Open', 'privacy_visibility': 'employees', 'user_id': cls.member.id})
        cls.open_step = cls.env['project.task'].create({
            'name': 'Open step', 'project_id': cls.open_project.id, 'activity_plan_id': cls.plan.id})

    TEMPLATE_SPEC = {
        'project_id': {'fields': {'display_name': {}}}, 'project_type_id': {'fields': {'display_name': {}}},
        'template_id': {'fields': {'display_name': {}}}, 'date_start': {}, 'user_id': {'fields': {'display_name': {}}},
        'line_ids': {'fields': {'task_id': {'fields': {'display_name': {}}}, 'exists': {}, 'date_end': {},
                                'user_id': {'fields': {'display_name': {}}}}}}
    PLAN_SPEC = {
        'task_id': {'fields': {'display_name': {}}}, 'plan_id': {'fields': {'display_name': {}}},
        'line_ids': {'fields': {'summary': {}, 'exists': {}, 'user_id': {'fields': {'display_name': {}}}}}}
    LINE_SPEC = {
        'task_id': {'fields': {'display_name': {}}}, 'user_id': {'fields': {'display_name': {}}},
        'date_start': {}, 'date_end': {}}

    def _assert_blocked(self, user, call):
        """被擋下，而且錯誤訊息（含開發者模式）也不含機密內容。"""
        Model = self.env(user=user, context={'lang': 'en_US'})
        try:
            with self.env.cr.savepoint():
                result = call(Model)
        except AccessError as error:
            self.assertNotIn('SECRET', str(error))
            return
        self.fail('not blocked: %s' % json.dumps(result, default=str))

    def test_outsider_cannot_read_them_directly(self):
        for record in (self.secret, self.step):
            self.assertFalse(record.with_user(self.outsider).has_access('read'))

    def test_web_save(self):
        for user in (self.outsider, self.employee):
            self._assert_blocked(user, lambda env: env['dobtor.project.template.apply'].web_save(
                {'project_id': self.secret.id}, self.TEMPLATE_SPEC))
            self._assert_blocked(user, lambda env: env['dobtor.activity.plan.apply'].web_save(
                {'task_id': self.step.id, 'plan_id': self.plan.id}, self.PLAN_SPEC))

    def test_create_with_context_default(self):
        self._assert_blocked(self.outsider, lambda env: env['dobtor.project.template.apply'].with_context(
            default_project_id=self.secret.id).create({}).project_id.sudo().display_name)
        self._assert_blocked(self.outsider, lambda env: env['dobtor.activity.plan.apply'].with_context(
            default_task_id=self.step.id).create({}).task_id.sudo().display_name)

    def test_write(self):
        wizard = self.env['dobtor.project.template.apply'].with_user(self.outsider).create(
            {'project_id': self.open_project.id})
        self.assertEqual(wizard.template_id, self.template)
        self._assert_blocked(self.outsider, lambda env: wizard.with_env(env).web_save(
            {'project_id': self.secret.id}, self.TEMPLATE_SPEC))
        self._assert_blocked(self.outsider, lambda env: wizard.line_ids.with_env(env).web_save(
            {'task_id': self.step.id}, self.LINE_SPEC))
        self._assert_blocked(self.outsider, lambda env: wizard.with_env(env).web_save(
            {'line_ids': [Command.update(wizard.line_ids.id, {'task_id': self.step.id})]}, self.TEMPLATE_SPEC))
        single = self.env['dobtor.activity.plan.apply'].with_user(self.outsider).create({'task_id': self.open_step.id})
        self._assert_blocked(self.outsider, lambda env: single.with_env(env).web_save(
            {'task_id': self.step.id}, self.PLAN_SPEC))

    def test_onchange(self):
        """onchange 不經過 create，也不經過存取權限檢查。"""
        for user in (self.outsider, self.employee):
            self._assert_blocked(user, lambda env: env['dobtor.project.template.apply'].onchange(
                {'project_id': self.secret.id}, ['project_id'], self.TEMPLATE_SPEC))
            self._assert_blocked(user, lambda env: env['dobtor.project.template.apply'].with_context(
                default_project_id=self.secret.id).onchange({}, [], self.TEMPLATE_SPEC))
            self._assert_blocked(user, lambda env: env['dobtor.project.template.apply'].onchange(
                {'line_ids': [[0, 'virtual_1', {'task_id': self.step.id}]]}, ['line_ids'], self.TEMPLATE_SPEC))
            self._assert_blocked(user, lambda env: env['dobtor.project.template.apply.line'].onchange(
                {'task_id': self.step.id}, ['task_id'], self.LINE_SPEC))
            self._assert_blocked(user, lambda env: env['dobtor.project.template.apply.line'].onchange(
                {'wizard_id': {'project_id': self.secret.id}}, ['wizard_id'], self.LINE_SPEC))
            self._assert_blocked(user, lambda env: env['dobtor.activity.plan.apply'].onchange(
                {'task_id': self.step.id, 'plan_id': self.plan.id}, ['task_id'], self.PLAN_SPEC))

    def test_other_users_wizard(self):
        """成員開的視窗裡有機密內容，別人不可讀。"""
        wizard = self.env['dobtor.project.template.apply'].with_user(self.member).create({'project_id': self.secret.id})
        single = self.env['dobtor.activity.plan.apply'].with_user(self.member).create(
            {'task_id': self.step.id, 'plan_id': self.plan.id})
        self.assertTrue(wizard.line_ids and single.line_ids)
        for record in (wizard, wizard.line_ids[0], single, single.line_ids[0]):
            self.assertTrue(record.with_user(self.member).has_access('read'))
            self.assertFalse(record.with_user(self.outsider).has_access('read'), record._name)

    def test_member_can_still_use_them(self):
        Wizard = self.env['dobtor.project.template.apply'].with_user(self.member)
        result = Wizard.onchange({'project_id': self.secret.id}, ['project_id'], self.TEMPLATE_SPEC)['value']
        self.assertEqual(str(result['date_start']), '2031-03-04')
        saved = Wizard.web_save({'project_id': self.secret.id}, self.TEMPLATE_SPEC)[0]
        self.assertIn(SECRET, saved['project_id']['display_name'])
        self.assertEqual(saved['line_ids'][0]['task_id']['id'], self.step.id)

    # ===== 同一個視窗執行兩次 =====

    def _names(self):
        return sorted(self.env['mail.activity'].search(
            [('res_model', '=', 'project.task'), ('res_id', '=', self.open_step.id)]).mapped('summary'))

    def _single(self):
        return self.env['dobtor.activity.plan.apply'].with_user(self.member).browse(
            self.open_step.with_user(self.member).action_step_apply_plan()['res_id'])

    def test_apply_same_window_twice(self):
        wizard = self._single()
        wizard.action_apply()
        wizard.action_apply()
        self.assertEqual(self._names(), ['One', 'Two'])

    def test_apply_two_windows(self):
        """兩個視窗都在待辦建立前開啟：第二個只補還沒有的。"""
        first, second = self._single(), self._single()
        first.line_ids.filtered(lambda line: line.summary == 'Two').selected = False
        first.action_apply()
        second.action_apply()
        self.assertEqual(self._names(), ['One', 'Two'])
        third = self._single()
        third.line_ids.write({'selected': True, 'exists': False})
        with self.assertRaises(UserError):
            third.action_apply()
        self.assertEqual(self._names(), ['One', 'Two'])

    def test_rebuild_on_purpose(self):
        """開窗時已標示「已經有」、使用者仍勾選的，可以再建一件；再按一次不會又多一件。"""
        self._single().action_apply()
        wizard = self._single()
        self.assertTrue(all(wizard.line_ids.mapped('exists')))
        wizard.line_ids[0].selected = True
        wizard.action_apply()
        wizard.action_apply()
        self.assertEqual(self._names(), ['One', 'One', 'Two'])

    # ===== 存成範本 =====

    def test_saved_template_name_of_confidential_project(self):
        manager = new_test_user(self.env, login='wa_manager', email='wa_manager@example.com',
                                groups='base.group_user,project.group_project_manager')

        def saved(project):
            action = project.with_user(manager).with_context(lang='en_US').action_save_as_template()
            return self.env['dobtor.project.template'].with_user(self.outsider).browse(action['res_id']).name
        name = saved(self.secret)
        self.assertNotIn(SECRET, name)
        self.assertNotIn('SECRET-NAME', name)
        self.assertEqual(name, 'SECRET-TYPE', '只用專案類型')
        self.secret.project_type_id = False
        self.assertEqual(saved(self.secret), 'Step Template')
        self.assertIn('Open', saved(self.open_project), '一般專案照舊')
