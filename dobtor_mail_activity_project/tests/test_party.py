# -*- coding: utf-8 -*-
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger


@tagged('post_install', '-at_install')
class TestParty(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.manager = new_test_user(
            cls.env, 'party_mgr', 'base.group_user,project.group_project_manager,base.group_partner_manager')
        cls.user = new_test_user(
            cls.env, 'party_user', 'base.group_user,project.group_project_user,base.group_partner_manager')
        cls.employee = new_test_user(cls.env, 'party_emp', 'base.group_user')
        Role = cls.env['project.party.role'].with_user(cls.manager)
        Role.sudo().search([('code', '=', 'client')]).code = False
        cls.client_role = Role.create({'name': 'Client', 'code': 'client'})
        cls.donor_role = Role.create({'name': 'Donor'})
        cls.type = cls.env['dobtor.project.type'].with_user(cls.manager).create({'name': 'Gift'})
        cls.alice, cls.bob = cls.env['res.partner'].create([{'name': 'Alice Party'}, {'name': 'Bob Party'}])
        cls.Project = cls.env['project.project'].with_user(cls.manager)
        cls.project = cls.Project.create({'name': 'Open case', 'privacy_visibility': 'employees'})
        cls.secret = cls.Project.create({'name': 'Secret case', 'privacy_visibility': 'followers'})
        cls.Party = cls.env['project.party'].with_user(cls.user)

    def _party(self, partner=None, role=None, project=None, **vals):
        return self.Party.create({
            'project_id': (project or self.project).id,
            'partner_id': partner.id if partner else False,
            'role_id': (role or self.donor_role).id, **vals})

    # ---------------------------------------------------------------- 關係人
    def test_duplicate_and_multiple_roles(self):
        self._party(self.alice)
        self.assertTrue(self._party(self.alice, self.client_role), '同一人可有多個角色')
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.cr.savepoint():
            self._party(self.alice)
        # 介面看到的是這段訊息，不是資料庫原文
        messages = {name: message for name, _def, message in self.Party._sql_constraints}
        self.assertIn('same role', messages['project_partner_role_uniq'])

    def test_source_and_name_required(self):
        self.assertTrue(self._party(contact_name='Only a name'))
        with self.assertRaises(ValidationError):
            self._party()
        with self.assertRaises(ValidationError):
            self._party(contact_name='   ')
        with self.assertRaises(ValidationError):
            self.Party.sudo().create({'partner_id': self.alice.id, 'role_id': self.donor_role.id})

    def test_single_main_contact(self):
        first = self._party(self.alice, is_main=True)
        other_project = self.Project.create({'name': 'Other', 'privacy_visibility': 'employees'})
        elsewhere = self._party(self.alice, project=other_project, is_main=True)
        second = self._party(self.bob, is_main=True)
        self.assertFalse(first.is_main)
        self.assertTrue(second.is_main)
        self.assertTrue(elsewhere.is_main, '別的專案不受影響')
        first.is_main = True
        self.assertFalse(second.is_main)
        (first | second).write({'is_main': True})
        self.assertEqual((first | second).filtered('is_main'), second, '一次勾兩位以最後一位為準')
        elsewhere.role_id = self.client_role
        elsewhere.project_id = self.project
        self.assertFalse(elsewhere.is_main, '搬到已有主要聯絡人的專案時以對方為準')
        self.assertTrue(second.is_main)

    def test_search_by_name(self):
        named = self._party(contact_name='Counterpart Wang')
        linked = self._party(self.alice)
        self.assertEqual(self.Party.search([('display_name', 'ilike', 'Counterpart')]), named)
        self.assertEqual(self.Party.search([('display_name', 'ilike', 'Alice Party')]), linked)
        self.assertEqual(named.display_name, 'Counterpart Wang')

    def test_source_values_follow_project(self):
        party = self._party(self.alice)
        self.assertFalse(party.project_type_id)
        self.project.write({'project_type_id': self.type.id, 'user_id': self.user.id})
        self.assertEqual(party.project_type_id, self.type)
        self.assertEqual(party.user_id, self.user)
        self.assertEqual(party.display_source, 'Open case')

    def test_stage_label_needs_stage_group(self):
        stage = self.env['project.project.stage'].create({'name': 'Doing'})
        self.project.sudo().stage_id = stage
        party = self._party(self.alice)
        group = self.env.ref('project.group_project_stages')
        self.env.ref('base.group_user').implied_ids -= group
        self.user.groups_id -= group
        self.assertFalse(party.stage_label)
        self.user.groups_id += group
        party.invalidate_recordset()
        self.assertEqual(party.stage_label, 'Doing')

    # ---------------------------------------------------------------- 刪除
    def test_delete_contact_explains_projects(self):
        self._party(self.alice)
        self.secret.sudo().party_ids = [Command.create(
            {'partner_id': self.alice.id, 'role_id': self.donor_role.id})]
        with self.assertRaises(UserError) as error:
            self.alice.with_user(self.user).unlink()
        self.assertIn('Open case', str(error.exception))
        self.assertNotIn('Secret case', str(error.exception))
        self.assertIn('Other projects', str(error.exception))
        self.bob.with_user(self.user).unlink()
        self.assertFalse(self.bob.exists())

    def test_role_in_use_cannot_be_deleted(self):
        self._party(self.alice)
        with self.assertRaises(UserError):
            self.donor_role.unlink()
        self.donor_role.active = False
        self.client_role.unlink()
        self.assertFalse(self.client_role.exists())

    # ---------------------------------------------------------------- 權限
    def test_confidential_project_hides_parties(self):
        party = self.env['project.party'].with_user(self.manager).create({
            'project_id': self.secret.id, 'partner_id': self.alice.id, 'role_id': self.donor_role.id})
        open_party = self._party(self.alice)
        for user in (self.user, self.employee):
            Party = self.env['project.party'].with_user(user)
            self.assertEqual(Party.search([('partner_id', '=', self.alice.id)]), open_party)
            self.assertFalse(Party.search([('display_name', 'ilike', 'Alice Party'), ('id', '=', party.id)]))
            self.env.invalidate_all()  # 真實請求沒有別人留下的快取
            with self.assertRaises(AccessError):
                party.with_user(user).read(['partner_id', 'display_source'])
        with self.assertRaises(AccessError):
            self._party(self.bob, project=self.secret)
        with self.assertRaises(AccessError):
            open_party.write({'project_id': self.secret.id, 'role_id': self.client_role.id})
        # 受邀後看得到
        self.secret.message_subscribe(partner_ids=self.user.partner_id.ids)
        self.env.invalidate_all()
        self.assertEqual(party.with_user(self.user).display_source, 'Secret case')
        # 一般員工可看不可改
        with self.assertRaises(AccessError):
            open_party.with_user(self.employee).note = 'x'

    def test_source_label_hidden_without_project_access(self):
        """日後由諮詢看得到列、看不到專案時，名稱仍不可露出。"""
        party = self.env['project.party'].sudo().create({
            'project_id': self.secret.id, 'partner_id': self.alice.id, 'role_id': self.donor_role.id})
        self.env['ir.rule'].create({
            'name': 'see every row', 'model_id': self.env['ir.model']._get_id('project.party'),
            'domain_force': "[(1, '=', 1)]", 'groups': [Command.link(self.env.ref('base.group_user').id)]})
        self.env.invalidate_all()
        self.assertFalse(party.with_user(self.employee).display_source)
        self.assertEqual(party.with_user(self.manager).display_source, 'Secret case')

    def test_type_count_and_management_rights(self):
        (self.project | self.secret).project_type_id = self.type
        self.assertEqual(self.type.project_count, 2)
        self.assertEqual(self.type.with_user(self.user).project_count, 1)
        for model in ('dobtor.project.type', 'project.party.role'):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.user).create({'name': 'No'})
        menus = self.env['ir.ui.menu'].with_user(self.user)._visible_menu_ids()
        manager_menus = self.env['ir.ui.menu'].with_user(self.manager)._visible_menu_ids()
        for xmlid in ('menu_dobtor_project_type', 'menu_project_party_role'):
            menu = self.env.ref('dobtor_mail_activity_project.' + xmlid)
            self.assertNotIn(menu.id, menus)
            self.assertIn(menu.id, manager_menus)

    # ---------------------------------------------------------------- 專案編號
    def test_project_ref_display_and_search(self):
        plain = self.project.display_name
        self.assertEqual(plain, 'Open case')
        self.project.project_ref = ' 114-001 '
        self.assertEqual(self.project.project_ref, '114-001')
        self.assertEqual(self.project.display_name, '114-001 Open case')
        self.assertEqual(self.secret.display_name, 'Secret case')
        Project = self.project.with_user(self.user)
        for term in ('114-001', 'Open case', '114-001 Open case'):
            self.assertIn(self.project.id, [r[0] for r in Project.name_search(term)], term)
        self.assertNotIn(self.project.id, [r[0] for r in Project.name_search('114-002')])

    def test_search_without_ref_is_unchanged(self):
        """沒有編號的專案，依名稱搜尋的結果與原生相同（包括空值與否定條件）。"""
        Project = self.project.with_user(self.user)
        ours = [('id', 'in', (self.project | self.secret).ids)]
        self.secret.message_subscribe(partner_ids=self.user.partner_id.ids)
        both = self.project | self.secret

        def found(operator, value):
            return Project.search(ours + [('display_name', operator, value)])
        self.assertFalse(found('=', False))
        self.assertEqual(found('!=', False), both)
        self.assertEqual(found('in', ['Open case', False]), self.project)
        self.assertEqual(found('not in', ['Open case']), self.secret)
        self.assertEqual(found('not ilike', 'Open'), self.secret)
        self.assertEqual(found('!=', 'Open case'), self.secret)
        self.project.project_ref = 'N-1'
        self.assertEqual(found('in', ['N-1']), self.project)
        self.assertEqual(found('not ilike', 'N-1'), self.secret)
        self.assertEqual(found('!=', 'N-1'), self.secret)

    def test_project_ref_unique_per_company(self):
        company = self.env.company
        other = self.env['res.company'].create({'name': 'Other Co'})
        Project = self.env['project.project']
        Project.create({'name': 'A', 'project_ref': 'R1', 'company_id': company.id})
        self.assertTrue(Project.create({'name': 'B', 'project_ref': 'R1', 'company_id': other.id}))
        with self.assertRaises(ValidationError), self.cr.savepoint():
            Project.create({'name': 'C', 'project_ref': 'R1', 'company_id': False})
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.cr.savepoint():
            Project.create({'name': 'D', 'project_ref': 'R1', 'company_id': company.id})
        shared = Project.create({'name': 'E', 'project_ref': 'R2', 'company_id': False, 'active': False})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            Project.create({'name': 'F', 'project_ref': shared.project_ref, 'company_id': company.id})
        Project.create([{'name': 'G', 'project_ref': ''}, {'name': 'H', 'project_ref': False}])

    def test_copy_clears_ref(self):
        self.project.write({'project_ref': 'C-1', 'project_type_id': self.type.id})
        copied = self.project.copy()
        self.assertFalse(copied.project_ref)
        self.assertEqual(copied.project_type_id, self.type)

    # ---------------------------------------------------------------- 主要委託人
    def test_customer_becomes_client_party(self):
        self.project.partner_id = self.alice
        self.assertFalse(self.project.party_ids, '一般專案不建立關係人')
        self.project.project_type_id = self.type
        self.assertEqual(self.project.party_ids.partner_id, self.alice)
        self.assertEqual(self.project.party_ids.role_id, self.client_role)
        self.assertTrue(self.project.party_ids.is_main)
        self.project.partner_id = self.bob
        self.assertEqual(self.project.party_ids.filtered('is_main').partner_id, self.bob)
        self.project.partner_id = self.alice
        self.assertEqual(len(self.project.party_ids), 2, '已有這個人就不重複加')

    def test_customer_keeps_chosen_main(self):
        self._party(self.alice, is_main=True)
        self.project.partner_id = self.bob
        added = self.project.party_ids.filtered(lambda p: p.partner_id == self.bob)
        self.assertEqual(added.role_id, self.client_role)
        self.assertFalse(added.is_main, '使用者指定的主要聯絡人不是委任人，不搶走')

    # ---------------------------------------------------------------- 畫面
    def test_form_hidden_until_used(self):
        self.env['dobtor.project.type'].with_context(active_test=False).search([]).active = False
        project = self.project
        self.assertFalse(project.show_party_fields)
        self.type.active = True
        project.invalidate_recordset()
        self.assertTrue(project.show_party_fields)
        # 裝了 CRM 橋接時，專案表單會計算商機數，沒有業務權限的人原本就打不開
        sales = self.env.ref('sales_team.group_sale_salesman', raise_if_not_found=False)
        if sales:
            self.manager.groups_id += sales
        with Form(project) as form:
            form.project_type_id = self.type
            form.project_ref = 'F-1'
            with form.party_ids.new() as line:
                line.contact_name = 'Form name'
                line.role_id = self.donor_role
        self.assertEqual(project.party_ids.contact_name, 'Form name')
