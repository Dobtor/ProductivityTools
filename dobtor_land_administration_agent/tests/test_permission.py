# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged

USER = 'dobtor_land_administration_agent.group_land_user'
MANAGER = 'dobtor_land_administration_agent.group_land_manager'


class LandCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.assistant, cls.agent, cls.outsider = (
            new_test_user(cls.env, login, groups=USER, email='%s@example.com' % login, tz='Asia/Taipei')
            for login in ('land_assistant', 'land_agent', 'land_outsider'))
        # 匯出是另外授權的原生群組；測試匯出會不會外洩時要先能匯出
        (cls.agent | cls.outsider).groups_id = [Command.link(cls.env.ref('base.group_allow_export').id)]
        cls.boss = new_test_user(cls.env, 'land_boss', groups=MANAGER, email='land_boss@example.com')
        cls.type = cls.env['dobtor.project.type'].create({'name': 'Test sale'})
        cls.client_role = cls.env['project.party.role'].search([('code', '=', 'client')], limit=1)
        cls.buyer = cls.env['project.party.role'].create({'name': 'Test buyer'})
        cls.partner = cls.env['res.partner'].create({'name': 'Test client'})

    def _lead(self, user, **vals):
        return self.env['crm.lead'].with_user(user).create({
            'name': 'Consultation', 'type': 'opportunity', 'partner_id': self.partner.id, 'user_id': user.id,
            'project_type_id': self.type.id, **vals})


@tagged('post_install', '-at_install')
class TestPermission(LandCase):
    """承辦能做日常工作，不能改範本與案由；管理者可以。"""

    def test_handler_daily_work(self):
        user = self.assistant
        # 接案
        lead = self._lead(user)
        lead.write({'party_ids': [Command.create({'contact_name': 'Seller', 'role_id': self.buyer.id})]})
        # 立案
        action = lead.action_engage()
        case = self.env['project.project'].with_user(user).browse(action['res_id'])
        self.assertTrue(lead.has_project)
        self.assertEqual(len(case.party_ids), 2)
        # 改案件、關係人
        running = self.env.ref('dobtor_land_administration_agent.case_stage_running')
        case.write({'project_ref': 'T-114-1', 'user_id': self.agent.id, 'assistant_id': user.id,
                    'stage_id': running.id})
        seller = case.party_ids.filtered('contact_name')
        seller.write({'partner_id': self.env['res.partner'].with_user(user).create({'name': 'Seller'}).id})
        case.write({'party_ids': [Command.create({'contact_name': 'Broker', 'role_id': self.buyer.id}),
                                  Command.delete(seller.id)]})
        self.assertEqual(len(case.party_ids), 2)
        # 步驟、里程碑
        milestone = self.env['project.milestone'].with_user(user).create({'name': 'First payment', 'project_id': case.id})
        milestone.name = 'Down payment'
        step = self.env['project.task'].with_user(user).create({
            'name': 'Contract', 'project_id': case.id, 'milestone_id': milestone.id, 'user_ids': [Command.set(user.ids)]})
        step.write({'name': 'Sign contract'})
        # 交辦到案件與步驟，完成待辦
        for record in (case, step):
            self.env['mail.activity.create.wizard'].with_user(user).with_context(
                active_model=record._name, active_id=record.id, active_ids=record.ids).create({
                    'summary': record._name, 'activity_user_id': user.id,
                    'partner_id': self.partner.id}).action_create_todo()
        todo = case.next_activity_id.with_user(user)
        self.assertEqual(todo.summary, 'project.project')
        self.env['mail.activity.done.wizard'].with_user(user).create({'activity_id': todo.id}).action_done()
        self.assertEqual(case.next_summary, 'project.task')

    def test_handler_cannot_delete_cases(self):
        case = self.env['project.project'].with_user(self.assistant).create({'name': 'Case'})
        with self.assertRaises(AccessError):
            case.unlink()
        self.assertTrue(case.with_user(self.boss).unlink())

    def test_handler_whole_process(self):
        """接案 → 立案 → 套用步驟範本 → 完成待辦與步驟，全程以助理帳號執行。"""
        plans = self.env['mail.activity.plan'].create([{
            'name': name, 'res_model': 'project.task', 'step_role': 'assistant',
            'template_ids': [Command.create({
                'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id, 'summary': 'To-do %s' % name,
                'responsible_type': 'project_assistant'})],
        } for name in ('Contract', 'Tax')])
        self.env['dobtor.project.template'].create({
            'name': 'Test template', 'project_type_id': self.type.id, 'is_default': True,
            'line_ids': [Command.create({'plan_id': plan.id, 'milestone_name': plan.name}) for plan in plans]})
        user = self.assistant
        lead = self._lead(user)
        case = self.env['project.project'].with_user(user).browse(lead.action_engage()['res_id'])
        wizard = self.env[case.action_apply_project_template()['res_model']].with_user(user).search(
            [('project_id', '=', case.id)], limit=1)
        wizard.assistant_id = user
        wizard.user_id = self.agent
        self.assertEqual(wizard.line_ids.mapped('plan_id'), plans)
        wizard.action_apply()
        steps = case._step_tasks()
        self.assertEqual(steps.mapped('name'), ['Contract', 'Tax'])
        self.assertEqual(steps.mapped('milestone_id.name'), ['Contract', 'Tax'])
        self.assertEqual(steps.mapped('stage_id.step_state'), ['doing', 'todo'], '階段要讀得到')
        with self.assertRaises(UserError):
            steps[0].action_step_done()
        for step in steps:
            todo = case.next_activity_id.with_user(user)
            self.assertEqual((todo.summary, todo.user_id), ('To-do %s' % step.name, user))
            self.env['mail.activity.done.wizard'].with_user(user).create({'activity_id': todo.id}).action_done()
            step.action_step_done()
        self.assertEqual(case.step_progress, '2 / 2')

    MASTER_DATA = ('dobtor.project.type', 'project.party.role', 'dobtor.project.template',
                   'dobtor.project.template.line', 'mail.activity.plan', 'mail.activity.plan.template',
                   'project.project.stage')

    def test_master_data_is_for_managers(self):
        for name in self.MASTER_DATA:
            handler, manager = (self.env[name].with_user(user) for user in (self.assistant, self.boss))
            self.assertTrue(handler.has_access('read'), name)
            for operation in ('create', 'write', 'unlink'):
                self.assertFalse(handler.has_access(operation), '%s %s' % (name, operation))
                self.assertTrue(manager.has_access(operation), '%s %s' % (name, operation))

    def test_master_data_records(self):
        """記錄規則也要擋與放行，不只看存取權限。"""
        stage = self.env.ref('dobtor_land_administration_agent.step_stage_todo')
        with self.assertRaises(AccessError):
            stage.with_user(self.assistant).name = 'x'
        for record in (self.type, self.buyer):
            with self.assertRaises(AccessError):
                record.with_user(self.assistant).name = 'x'
            record.with_user(self.boss).name = 'Renamed'
        plan = self.env['mail.activity.plan'].with_user(self.boss).create({
            'name': 'Plan', 'res_model': 'project.task',
            'template_ids': [Command.create({
                'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id, 'summary': 'A'})]})
        plan.template_ids.summary = 'B'
        with self.assertRaises(AccessError):
            plan.template_ids.with_user(self.assistant).summary = 'C'
        self.assertFalse(stage.user_id, '個人階段只有建立者看得到')
        stage.with_user(self.boss).name = 'Renamed'

    def test_other_project_users_are_unchanged(self):
        """專案的新增、修改權只來自承辦群組，沒加入的專案使用者與原生相同。"""
        native = new_test_user(self.env, 'land_native', groups='project.group_project_user')
        Project = self.env['project.project']
        for operation in ('write', 'create', 'unlink'):
            self.assertFalse(Project.with_user(native).has_access(operation), operation)
        self.assertTrue(Project.with_user(self.assistant).has_access('write'))
        for group in ('project.group_project_stages', 'project.group_project_milestone',
                      'project.group_project_task_dependencies'):
            self.assertTrue(self.assistant.has_group(group), group)
