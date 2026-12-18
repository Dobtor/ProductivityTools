# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.addons.mail.tools.discuss import Store
from odoo.tests.common import TransactionCase, new_test_user, tagged

USER = 'dobtor_land_administration_agent.group_land_user'
MANAGER = 'dobtor_land_administration_agent.group_land_manager'


class LandCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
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

    def test_marking_confidential_keeps_the_team_in(self):
        """改成機密的人、承辦、協辦都要看得到，否則一存檔就把自己鎖在外面。"""
        case = self.env['project.project'].create({'name': 'Case', 'user_id': self.agent.id})
        case.message_unsubscribe(case.message_partner_ids.ids)
        case.with_user(self.assistant).web_save({'privacy_visibility': 'followers'}, {'name': {}})
        self.env.invalidate_all()
        visible = [user for user in (self.assistant, self.agent, self.outsider)
                   if self.env['project.project'].with_user(user).search_count([('id', '=', case.id)])]
        self.assertEqual(visible, [self.assistant, self.agent])
        case.with_user(self.agent).assistant_id = self.outsider
        self.env.invalidate_all()
        self.assertEqual(case.with_user(self.outsider).name, 'Case', '指定為協辦就是受邀')
        created = self.env['project.project'].with_user(self.assistant).create({
            'name': 'New', 'privacy_visibility': 'followers', 'user_id': False})
        self.env.invalidate_all()
        self.assertEqual(created.with_user(self.assistant).name, 'New')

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


class ConfidentialCase(LandCase):
    """同一個機密案件：agent 受邀，outsider 沒有；兩人都看得到來源諮詢。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        lead = cls.env['crm.lead'].create({
            'name': 'Consultation', 'type': 'opportunity', 'partner_id': cls.partner.id, 'user_id': False,
            'project_type_id': cls.type.id})
        lead.action_engage()
        cls.lead, cls.case = lead, lead.project_id
        cls.case.write({'name': 'SECRETNAME', 'project_ref': 'SECRET-1', 'privacy_visibility': 'followers',
                        'stage_id': cls.env.ref('dobtor_land_administration_agent.case_stage_running').id})
        cls.case.message_unsubscribe(cls.case.message_partner_ids.ids)
        cls.case.message_subscribe(cls.agent.partner_id.ids)
        cls.step = cls.env['project.task'].create({'name': 'SECRETSTEP', 'project_id': cls.case.id})
        cls.hidden_party = cls.env['project.party'].create({
            'project_id': cls.case.id, 'contact_name': 'SECRETPARTY', 'role_id': cls.buyer.id})
        cls.open_case = cls.env['project.project'].create({
            'name': 'Open case', 'project_type_id': cls.type.id, 'partner_id': cls.partner.id})
        todo = {'user_id': cls.agent.id, 'date_deadline': fields.Date.today()}
        cls.todos = cls.env['mail.activity'].create([
            {**todo, 'summary': 'SECRET on case', 'res_model_id': cls.env['ir.model']._get_id('project.project'),
             'res_id': cls.case.id},
            {**todo, 'summary': 'SECRET on step', 'res_model_id': cls.env['ir.model']._get_id('project.task'),
             'res_id': cls.step.id},
            {**todo, 'summary': 'SECRET standalone', 'project_id': cls.case.id},
            {**todo, 'summary': 'SECRET on consultation', 'res_model_id': cls.env['ir.model']._get_id('crm.lead'),
             'res_id': cls.lead.id, 'project_id': cls.case.id},
        ])

    def _as(self, user, record):
        self.env.flush_all()
        self.env.invalidate_all()
        if isinstance(record, str):
            return self.env[record].with_user(user)
        return record.with_user(user)

    def assertClean(self, value, label=''):
        self.assertNotIn('SECRET', json.dumps(value, default=str), label)

    def assertShown(self, value, label=''):
        self.assertIn('SECRET', json.dumps(value, default=str), label)


@tagged('post_install', '-at_install')
class TestConfidential(ConfidentialCase):

    def test_case(self):
        for user, seen in ((self.agent, True), (self.boss, True), (self.outsider, False)):
            Project = self._as(user, 'project.project')
            self.assertEqual(bool(Project.search([('id', '=', self.case.id)])), seen)
            for text in ('SECRETNAME', 'SECRET-1'):
                self.assertEqual(bool(Project.name_search(text)), seen)
            check = self.assertShown if seen else self.assertClean
            check(Project.web_search_read([], {'display_name': {}, 'next_summary': {}, 'attention': {}}), 'list')
            check(Project.read_group([], ['project_ref'], ['project_ref']), 'read_group')
            step = self._as(user, 'project.task')
            check(step.name_search('SECRETSTEP'), 'step')
            check(step.read_group([], ['project_id'], ['project_id']), 'steps by case')
        with self.assertRaises(AccessError):
            self._as(self.outsider, self.case).read(['name'])
        with self.assertRaises(AccessError):
            self._as(self.outsider, self.case).export_data(['project_ref'])
        self.assertShown(self._as(self.agent, self.case).export_data(['project_ref']))

    def test_count_on_case_type(self):
        self.assertEqual(self._as(self.agent, self.type).project_count, 2)
        self.assertEqual(self._as(self.outsider, self.type).project_count, 1, '數量也不可透露')

    def test_party(self):
        """來源諮詢兩人都看得到；立案後以案件的權限為準。"""
        rows = self.case.party_ids
        self.assertTrue(rows.lead_id, '前提：有一列是由諮詢帶過來的')
        spec = {'display_name': {}, 'project_id': {'fields': {'display_name': {}}}, 'source_ref': {},
                'display_source': {}, 'role_id': {'fields': {'display_name': {}}}}
        for user, seen in ((self.agent, True), (self.outsider, False)):
            Party = self._as(user, 'project.party')
            check = self.assertShown if seen else self.assertClean
            self.assertEqual(Party.search([('id', 'in', rows.ids)]), rows if seen else Party)
            check(Party.web_search_read([], spec))
            check(Party.name_search('SECRETPARTY'))
            check(Party.search([]).export_data(['display_source', 'project_id', 'project_id/name']))
            for groupby in ('project_id', 'project_stage_id', 'project_type_id', 'user_id', 'role_id'):
                groups = Party.read_group([('id', 'in', rows.ids)], ['__count'], [groupby])
                self.assertEqual(bool(groups), seen, groupby)
            check(Party.read_group([], ['__count'], ['project_id']))
            check(Party.search_panel_select_range('project_id', enable_counters=True))
            for domain in ([('project_id.name', 'ilike', 'SECRET')], [('project_id', 'ilike', 'SECRET')],
                           [('project_id.project_ref', '=', 'SECRET-1')], [('lead_id', '=', self.lead.id)]):
                self.assertEqual(bool(Party.search_count(domain)), seen, domain)
        for name in ('project_type_id', 'user_id', 'project_stage_id', 'project_id'):
            with self.assertRaises(AccessError):
                self._as(self.outsider, rows).read([name])

    def test_party_before_the_case_follows_the_consultation(self):
        lead = self._lead(self.outsider)
        self.assertEqual(self._as(self.outsider, lead).party_ids.partner_id, self.partner)
        self.assertFalse(self._as(self.agent, 'project.party').search([('lead_id', '=', lead.id)]), '別人的諮詢')

    def test_contact(self):
        self.assertEqual(self._as(self.agent, self.partner).party_count, 2)
        partner = self._as(self.outsider, self.partner)
        self.assertEqual(partner.party_count, 1)
        action = partner.action_view_related_projects()
        listed = self._as(self.outsider, 'project.party').search(action['domain'])
        self.assertEqual(listed.project_id, self.open_case)
        self.assertClean(partner.read(['party_ids', 'party_count', 'display_name']))
        self.assertEqual(partner.party_ids, listed)
        self.assertFalse(self._as(self.outsider, 'res.partner').search([('party_ids.project_id', '=', self.case.id)]))
        self.assertTrue(self._as(self.agent, 'res.partner').search([('party_ids.project_id', '=', self.case.id)]))

    def test_delete_contact_message(self):
        for user, seen in ((self.agent, True), (self.outsider, False)):
            with self.assertRaises(UserError) as error:
                self._as(user, self.partner).unlink()
            (self.assertShown if seen else self.assertClean)(str(error.exception))

    def test_duplicate_case_number_message(self):
        case = self._as(self.outsider, 'project.project').create({'name': 'Mine'})
        with self.assertRaises(UserError) as error:
            case.project_ref = 'SECRET-1'
        self.assertNotIn('SECRETNAME', str(error.exception), '只知道號碼有人用，不知道是哪一件')

    def test_consultation(self):
        """諮詢本身看得到，但不可帶出卷號、案名。"""
        spec = {'display_name': {}, 'project_id': {'fields': {'display_name': {}}}, 'has_project': {},
                'project_party_ids': {'fields': {'display_name': {}}}}
        for user, seen in ((self.agent, True), (self.outsider, False)):
            lead = self._as(user, self.lead)
            check = self.assertShown if seen else self.assertClean
            check(lead.read(['name', 'project_id']), 'read')
            check(lead.web_read(spec), 'web_read')
            Lead = self._as(user, 'crm.lead')
            mine = [('id', '=', self.lead.id)]
            check(Lead.web_search_read(mine, spec), 'list')
            check(Lead.read_group(mine, ['__count'], ['project_id']), 'read_group')
            check(Lead.web_read_group(mine, ['__count'], ['project_id', 'stage_id'], lazy=False), 'web_read_group')
            check(Lead.search_panel_select_range('project_id', enable_counters=True, search_domain=mine), 'panel')
            exported = (lead | self._lead(user, name='Other')).export_data(['name', 'project_id', 'project_id/name'])
            check(exported, 'export')
            self.assertEqual([row[0] for row in exported['datas']], ['Consultation', 'Other'])
            for domain in ([('project_id', 'ilike', 'SECRET')], [('project_id.project_ref', '=', 'SECRET-1')]):
                self.assertEqual(bool(Lead.search_count(domain)), seen, domain)
            self.assertEqual(lead.read(['has_project'])[0]['has_project'], True)
        self.assertEqual(self._as(self.outsider, self.lead).read(['project_id'])[0]['project_id'], False)

    def test_todo(self):
        for user, count in ((self.agent, 4), (self.boss, 4), (self.outsider, 0)):
            Activity = self._as(user, 'mail.activity')
            mine = [('id', 'in', self.todos.ids)]
            self.assertEqual(Activity.search_count(mine), count)
            self.assertEqual(len(Activity.search(mine)), count)
            check = self.assertShown if count else self.assertClean
            check(Activity.web_search_read(mine, {
                'summary': {}, 'res_name': {}, 'res_document_display': {},
                'project_id': {'fields': {'display_name': {}}}}))
            check(Activity.read_group(mine, ['__count'], ['res_name']))
            check(Activity.read_group(mine, ['__count'], ['project_id']))
            check(Activity.web_read_group([], ['__count'], ['project_id']))
        for todo in self.todos:
            with self.assertRaises(AccessError):
                self._as(self.outsider, todo).read(['summary'])
            with self.assertRaises(AccessError):
                self._as(self.outsider, todo).export_data(['summary'])

    def test_todo_labels(self):
        """卡片上的案件名稱：自己的待辦看得到，但沒受邀就不顯示案件；快取裡有 sudo 讀過的名稱也一樣。"""
        case_todo, standalone = self.env['mail.activity'].create([{
            'summary': 'Own', 'user_id': self.outsider.id, 'date_deadline': fields.Date.today(), **target} for target in (
                {'res_model_id': self.env['ir.model']._get_id('project.project'), 'res_id': self.case.id},
                {'project_id': self.case.id})])
        # 原生會讓負責人追蹤待辦的文件；收回邀請後待辦還在
        self.case.message_unsubscribe(self.outsider.partner_id.ids)
        own = self._as(self.outsider, case_todo | standalone)
        self.case.sudo().display_name  # 讓快取留有名稱
        self.assertEqual(own.mapped('project_label'), [False, False])
        rows = own.web_read({'project_label': {}, 'step_label': {}})
        self.assertEqual([row['project_label'] for row in rows], [False, False])
        for user in (self.agent, self.boss):
            # 掛在諮詢上的待辦顯示諮詢名稱，不在這裡比對
            for todo in self._as(user, self.todos[:3] | case_todo | standalone):
                self.assertEqual(todo.project_label, 'SECRET-1 SECRETNAME', todo.summary)
            self.assertEqual(self._as(user, self.todos[1]).step_label, 'SECRETSTEP')

    def test_own_todo_on_a_case_without_invitation(self):
        """原生：自己的待辦一定看得到，包括文件名稱（不然不知道要做什麼）；案件欄位仍不顯示。"""
        standalone, on_step = self.todos[2], self.todos[1]
        # 原生把沒有文件的待辦直接改派給別人會出錯，所以重新建立
        standalone = standalone.copy({'user_id': self.outsider.id})
        on_step.sudo().with_context(allow_user_change=True).user_id = self.outsider
        todo = self._as(self.outsider, standalone)
        self.assertEqual(todo.read(['summary', 'project_id'])[0]['project_id'], False)
        groups = self._as(self.outsider, 'mail.activity').read_group(
            [('id', '=', standalone.id)], ['__count'], ['project_id'])
        self.assertEqual(groups[0]['project_id'][1], 'Restricted case')
        self.assertEqual(todo.export_data(['summary', 'project_id'])['datas'], [['SECRET standalone', '']])
        self.assertEqual(self._as(self.outsider, on_step).res_name, 'SECRETSTEP')
        with self.assertRaises(AccessError):
            self._as(self.outsider, self.case).read(['name'])

    def test_relation_diagram(self):
        Activity = self._as(self.agent, 'mail.activity')
        self.assertShown(Activity.get_relation_tree(partner_id=self.partner.id))
        for kwargs in ({'partner_id': self.partner.id}, {'project_id': self.case.id},
                       {'res_model': 'crm.lead', 'res_id': self.lead.id}):
            try:
                tree = self._as(self.outsider, 'mail.activity').get_relation_tree(**kwargs)
            except AccessError as error:
                self.assertClean(str(error))
            else:
                self.assertClean(tree, kwargs)

    def test_access_error_in_debug_mode(self):
        """開發者模式的權限錯誤原生會列出紀錄名稱。"""
        self.assertTrue(self.outsider._has_group('base.group_no_one'))
        origin = type(self.env['res.users']).has_group
        with patch.object(type(self.env['res.users']), 'has_group', lambda users, group: (
                True if group == 'base.group_no_one' else origin(users, group))):
            for record in (self.case, self.step, self.hidden_party):
                with self.assertRaises(AccessError) as error:
                    self._as(self.outsider, record).read(['display_name'])
                self.assertClean(str(error.exception))
                self.assertIn(str(record.id), str(error.exception))


@tagged('post_install', '-at_install')
class TestConfidentialReview(ConfidentialCase):
    """獨立審查重現過的外洩途徑。"""

    def _chatter(self, user, record):
        """聊天區實際收到的資料。"""
        store = Store()
        self._as(user, record).message_ids._to_store(store, for_current_user=True)
        return store.get_result()

    def test_tracking_on_consultation(self):
        """諮詢換案件的追蹤值；先記錄、後來才設成機密的舊紀錄也要遮。"""
        lead = self._lead(self.outsider, user_id=self.outsider.id)
        self.env.flush_all()
        self.env.cr.precommit.run()
        lead.sudo().project_id = self.case
        self.env.flush_all()
        self.env.cr.precommit.run()
        tracking = lead.sudo().message_ids.tracking_value_ids.filtered(lambda t: t.field_id.name == 'project_id')
        self.assertIn('SECRETNAME', tracking.mapped('new_value_char')[0], '前提：資料庫裡有案名')
        self.assertClean(self._chatter(self.outsider, lead))
        self.assertIn('Restricted case', json.dumps(self._chatter(self.outsider, lead), default=str))
        self.assertShown(self._chatter(self.boss, lead))
        lead.sudo().project_id = self.open_case
        self.env.flush_all()
        self.env.cr.precommit.run()
        chatter = self._chatter(self.outsider, lead)
        self.assertClean(chatter)
        self.assertIn('Open case', json.dumps(chatter, default=str), '看得到的案件照常顯示')

    def test_tracking_in_notifications(self):
        """通知信由改的人寄出，收件人可能沒受邀：機密案件一律不寫案名。"""
        lead = self._lead(self.agent)
        self.env.cr.precommit.run()
        lead.with_user(self.agent).project_id = self.case
        self.env.flush_all()
        self.env.cr.precommit.run()
        message = lead.sudo().message_ids.filtered('tracking_value_ids')[:1]
        lead = self._as(self.agent, lead)
        values = lead._notify_by_email_prepare_rendering_context(message.with_user(self.agent), {})
        self.assertTrue(values['tracking_values'])
        self.assertClean(values['tracking_values'])
        self.assertClean(lead._generate_tracking_message(message.with_user(self.agent)))

    def test_any_document_linked_to_a_case(self):
        """不是只有諮詢與待辦：任何連到專案的欄位都要遮（會議記錄、報價單、工時…）。"""
        models = [name for name in ('note.note', 'sale.order', 'mail.activity.create.wizard') if name in self.env]
        checked = []
        for name in models:
            field = self.env[name]._fields.get('project_id')
            if not field or field.comodel_name != 'project.project':
                continue
            checked.append(name)
            vals = {'note.note': {'name': 'N'}, 'sale.order': {'partner_id': self.partner.id}}.get(name, {})
            for user, seen in ((self.agent, True), (self.outsider, False)):
                owned = {'user_id': user.id} if 'user_id' in self.env[name]._fields else {}
                record = self.env[name].with_user(user).create({**vals, **owned})
                record.sudo().project_id = self.case
                record = self._as(user, record)
                check = self.assertShown if seen else self.assertClean
                check(record.read(['project_id']), name)
                check(record.web_read({'project_id': {'fields': {'display_name': {}}}}), name)
                if not record._transient:
                    check(record.read_group([('id', '=', record.id)], ['__count'], ['project_id']), name)
                    check(record.export_data(['project_id']), name)
        self.assertIn('mail.activity.create.wizard', checked)

    def test_onchange_does_not_reveal_the_name(self):
        """知道編號就用 onchange 查名稱。"""
        spec = {'project_id': {'fields': {'display_name': {}}}, 'name': {}}
        for user, seen in ((self.agent, True), (self.outsider, False)):
            self.assertClean(self._as(self.outsider, 'crm.lead').onchange(
                {'project_id': self.case.id, 'name': 'x'}, ['project_id'], spec))
            values = self._as(user, 'crm.lead').with_context(default_project_id=self.case.id).onchange({}, [], spec)
            (self.assertShown if seen else self.assertClean)(values)

    def test_todo_access_error_in_debug_mode(self):
        origin = type(self.env['res.users']).has_group
        with patch.object(type(self.env['res.users']), 'has_group', lambda users, group: (
                True if group == 'base.group_no_one' else origin(users, group))):
            for todo in self.todos:
                with self.assertRaises(AccessError) as error:
                    self._as(self.outsider, todo).read(['summary'])
                self.assertClean(str(error.exception), todo.summary)

    def test_cannot_push_todos_into_a_hidden_case(self):
        """用編號把待辦塞進看不到的案件：不可以變成該案的下一步或讓它逾期。"""
        self.todos.unlink()
        self.env.flush_all()
        before = self.case.attention
        yesterday = fields.Date.subtract(fields.Date.today(), days=3)
        Activity = self._as(self.outsider, 'mail.activity')
        created = Activity.create({'summary': 'X', 'user_id': self.outsider.id, 'date_deadline': yesterday,
                                   'project_id': self.case.id})
        mine = Activity.create({'summary': 'Y', 'user_id': self.outsider.id, 'date_deadline': yesterday,
                                'project_id': self.open_case.id})
        mine.write({'project_id': self.case.id})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(self.case.next_activity_id)
        self.assertEqual(self.case.attention, before)
        self.assertFalse(created.sudo().project_id)
        self.assertEqual(mine.sudo().project_id, self.open_case, '改不進去，維持原本的案件')
        # 受邀的人、系統流程（會議記錄、服務支援以 sudo 帶入）照常
        allowed = self._as(self.agent, 'mail.activity').create({
            'summary': 'Z', 'user_id': self.agent.id, 'date_deadline': yesterday, 'project_id': self.case.id})
        self.assertEqual(self.case.next_activity_id, allowed)
        by_system = Activity.sudo().create({'summary': 'S', 'user_id': self.outsider.id, 'project_id': self.case.id})
        self.assertEqual(by_system.project_id, self.case)
        self._as(self.outsider, by_system).write({'summary': 'Renamed'})
        self.assertEqual(by_system.project_id, self.case, '改別的欄位不會把案件洗掉')

    def test_todos_on_steps_are_grouped_by_case(self):
        """從步驟的聊天區建立的待辦沒有填案件；依案件分組時也要在那一案。"""
        todo = self.env['mail.activity'].with_user(self.agent).create({
            'summary': 'T', 'user_id': self.agent.id, 'res_model_id': self.env['ir.model']._get_id('project.task'),
            'res_id': self.step.id})
        self.assertEqual(todo.project_id, self.case)
        self.step.project_id = self.open_case
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(todo.project_id, self.open_case)
