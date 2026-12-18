# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestLeadParty(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        # 承辦：能建立專案、自己的商機
        cls.user = new_test_user(
            cls.env, 'lp_user',
            'base.group_user,project.group_project_manager,sales_team.group_sale_salesman,base.group_partner_manager')
        # 只有業務權限，看不到未受邀的機密專案
        cls.sales = new_test_user(cls.env, 'lp_sales', 'base.group_user,sales_team.group_sale_salesman')
        cls.sales2 = new_test_user(cls.env, 'lp_sales2', 'base.group_user,sales_team.group_sale_salesman')
        Role = cls.env['project.party.role']
        Role.search([('code', '=', 'client')]).code = False
        cls.client_role, cls.buyer = Role.create([{'name': 'Client', 'code': 'client'}, {'name': 'Buyer'}])
        cls.type = cls.env['dobtor.project.type'].create({'name': 'Sale'})
        cls.alice, cls.bob = cls.env['res.partner'].create([{'name': 'LP Alice'}, {'name': 'LP Bob'}])
        cls.presales = cls.env['project.project'].create({'name': 'LP Presales', 'allow_timesheets': True})
        cls.team = cls.env['crm.team'].create({'name': 'LP Team', 'presales_project_id': cls.presales.id})
        cls.Party = cls.env['project.party']

    def _lead(self, user=None, **vals):
        user = user or self.user
        return self.env['crm.lead'].with_user(user).create({
            'name': 'LP Lead', 'type': 'opportunity', 'partner_id': self.alice.id, 'user_id': user.id,
            'team_id': self.team.id, 'project_type_id': self.type.id, **vals})

    # ------------------------------------------------------------ 諮詢階段
    def test_customer_becomes_client(self):
        lead = self._lead()
        self.assertEqual(lead.party_ids.partner_id, self.alice)
        self.assertEqual(lead.party_ids.role_id, self.client_role)
        self.assertTrue(lead.party_ids.is_main)
        lead.partner_id = self.bob
        self.assertEqual(lead.party_ids.filtered('is_main').partner_id, self.bob)
        lead.partner_id = self.alice
        self.assertEqual(len(lead.party_ids), 2)

    def test_nothing_without_types(self):
        self.env['dobtor.project.type'].with_context(active_test=False).search([]).active = False
        lead = self._lead(project_type_id=False)
        self.assertFalse(lead.party_ids)
        self.assertFalse(lead.show_party_fields)
        lead.action_create_project_from_lead()
        self.assertFalse(lead.project_id.party_ids)

    def test_shared_project_is_not_a_case(self):
        lead = self._lead()
        self.assertEqual(lead.project_id, self.presales)
        self.assertFalse(lead.has_project)
        self.assertFalse(lead.party_ids.project_id)
        self.assertFalse(self.presales.party_ids)
        self.assertFalse(self.presales.project_type_id)

    def test_duplicate_role_in_inquiry(self):
        lead = self._lead()
        with self.assertRaises(ValidationError) as error:
            self.Party.with_user(self.user).create({
                'lead_id': lead.id, 'partner_id': self.alice.id, 'role_id': self.client_role.id})
        self.assertIn('LP Alice', str(error.exception))
        self.Party.with_user(self.user).create({
            'lead_id': lead.id, 'partner_id': self.alice.id, 'role_id': self.buyer.id})

    def test_one_main_per_inquiry(self):
        lead = self._lead()
        client = lead.party_ids
        added = self.Party.with_user(self.user).create({
            'lead_id': lead.id, 'partner_id': self.bob.id, 'role_id': self.buyer.id, 'is_main': True})
        self.assertFalse(client.is_main)
        self.assertTrue(added.is_main)

    # ------------------------------------------------------------ 立案
    def test_engage(self):
        lead = self._lead()
        counterpart = self.Party.with_user(self.user).create({
            'lead_id': lead.id, 'contact_name': 'Counterpart', 'role_id': self.buyer.id})
        client = lead.party_ids - counterpart
        activity = self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('crm.lead'), 'res_id': lead.id,
            'summary': 'Call', 'user_id': self.user.id})
        activity.project_id = self.presales
        action = lead.action_engage()
        project = lead.project_id
        self.assertTrue(lead.has_project)
        self.assertEqual((action['res_model'], action['res_id']), ('project.project', project.id))
        self.assertEqual(project.project_type_id, self.type)
        self.assertEqual(project.partner_id, self.alice)
        self.assertFalse(project.user_id)
        self.assertFalse(project.date_start or project.date)
        self.assertTrue(lead.stage_id.is_won)
        self.assertEqual(project.party_ids, client | counterpart, '同一筆資料，不複製')
        self.assertEqual(project.party_ids.lead_id, lead, '保留來源諮詢')
        self.assertTrue(client.is_main)
        self.assertEqual(activity.project_id, project, '待辦跟著搬')
        # 再按一次只開啟
        count = self.env['project.project'].search_count([])
        self.assertEqual(lead.action_engage()['res_id'], project.id)
        self.assertEqual(self.env['project.project'].search_count([]), count)

    def test_engage_needs_customer_and_type(self):
        for missing in ('partner_id', 'project_type_id'):
            lead = self._lead(**{missing: False})
            with self.assertRaises(UserError):
                lead.action_engage()
            self.assertFalse(lead.has_project)
        # 既有「建立專案」按鈕不受此限
        lead = self._lead(partner_id=False, project_type_id=False)
        lead.action_create_project_from_lead()
        self.assertTrue(lead.has_project)
        self.assertEqual(lead.project_id.user_id, self.user)
        self.assertFalse(lead.stage_id.is_won)

    def test_engage_lost_inquiry(self):
        lead = self._lead()
        lead.action_set_lost()
        lead.action_engage()
        self.assertTrue(lead.active)
        self.assertTrue(lead.stage_id.is_won)

    def test_engage_without_won_stage(self):
        self.env['crm.stage'].search([('is_won', '=', True)]).is_won = False
        lead = self._lead()
        stage = lead.stage_id
        lead.action_engage()
        self.assertEqual(lead.stage_id, stage, '沒有成交階段時不可把階段清空')

    # ------------------------------------------------------------ 立案後互通
    def _engaged(self, **vals):
        lead = self._lead(**vals)
        lead.action_engage()
        return lead, lead.project_id

    def test_two_way_sync(self):
        lead, project = self._engaged()
        lead.write({'project_party_ids': [Command.create(
            {'partner_id': self.bob.id, 'role_id': self.buyer.id})]})
        added = project.party_ids.filtered(lambda p: p.partner_id == self.bob)
        self.assertEqual(added.lead_id, lead)
        self.assertEqual(lead.project_party_ids, project.party_ids)
        lead.write({'project_party_ids': [Command.update(added.id, {'note': '1/2'})]})
        self.assertEqual(added.note, '1/2')
        added.note = '1/3'
        self.assertEqual(lead.project_party_ids.filtered(lambda p: p == added).note, '1/3')
        project.party_ids = [Command.create({'contact_name': 'From project', 'role_id': self.buyer.id})]
        self.assertIn('From project', lead.project_party_ids.mapped('contact_name'))
        lead.write({'project_party_ids': [Command.delete(added.id)]})
        self.assertFalse(added.exists())
        project.party_ids.filtered('contact_name').unlink()
        self.assertEqual(lead.project_party_ids.partner_id, self.alice)
        # 別的專案的列不可經由這裡修改
        _other_lead, other_project = self._engaged()
        with self.assertRaises(UserError):
            lead.write({'project_party_ids': [Command.update(other_project.party_ids.id, {'note': 'x'})]})

    def test_form_edit(self):
        lead = self._lead()
        with Form(lead) as form:
            with form.party_ids.new() as line:
                line.contact_name = 'Before'
                line.role_id = self.buyer
        self.assertIn('Before', lead.party_ids.mapped('contact_name'))
        lead.action_engage()
        with Form(lead) as form:
            with form.project_party_ids.edit(0) as line:
                line.note = 'Edited'
            with form.project_party_ids.new() as line:
                line.partner_id = self.bob
                line.role_id = self.buyer
        parties = lead.project_id.party_ids
        self.assertIn('Edited', parties.mapped('note'))
        self.assertEqual(len(parties), 3)

    def test_second_inquiry_shares_and_merges(self):
        _lead, project = self._engaged()
        second = self._lead()
        self.Party.with_user(self.user).create({
            'lead_id': second.id, 'partner_id': self.bob.id, 'role_id': self.buyer.id, 'is_main': True})
        second.project_id = project
        self.assertEqual(len(project.party_ids), 2, '相同聯絡人與角色併入')
        self.assertEqual(second.project_party_ids, project.party_ids)
        self.assertEqual(project.party_ids.filtered('is_main').partner_id, self.alice, '專案原有的主要聯絡人不變')
        self.assertFalse(self.Party.search([('lead_id', '=', second.id), ('project_id', '=', False)]))
        # 立案後直接在來源新增，也屬於專案
        late = self.Party.with_user(self.user).create({
            'lead_id': second.id, 'contact_name': 'Late', 'role_id': self.buyer.id})
        self.assertEqual(late.project_id, project)

    def test_lost_keeps_parties(self):
        lead = self._lead()
        party = lead.party_ids
        self.assertEqual(party.display_source, 'LP Lead (Inquiry)')
        self.assertEqual(party.stage_label, lead.stage_id.name)
        lead.action_set_lost()
        self.assertTrue(party.exists())
        self.assertEqual(party.with_user(self.user).stage_label, 'Not engaged')
        self.assertEqual(self.alice.with_user(self.user).party_count, 1, '失單的諮詢仍可從聯絡人查到')
        self.assertEqual(party.project_type_id, self.type)
        self.assertEqual(party.user_id, self.user)

    def test_delete_lead(self):
        lead = self._lead()
        party = lead.party_ids
        lead.sudo().unlink()
        self.assertFalse(party.exists())
        lead, project = self._engaged()
        lead.sudo().unlink()
        self.assertEqual(project.party_ids.partner_id, self.alice, '已在專案的列要留下')

    def test_merge_leads(self):
        first, second = self._lead(), self._lead()
        self.Party.with_user(self.user).create({
            'lead_id': second.id, 'partner_id': self.bob.id, 'role_id': self.buyer.id})
        merged = (first | second).sudo().merge_opportunity()
        self.assertEqual(merged.party_ids.partner_id, self.alice | self.bob)
        self.assertEqual(len(merged.party_ids), 2)
        self.assertEqual(len(merged.party_ids.filtered('is_main')), 1)

    # ------------------------------------------------------------ 權限
    def test_visible_through_lead(self):
        party = self._lead(user=self.sales).party_ids
        self.env.invalidate_all()
        self.assertEqual(party.with_user(self.sales).display_source, 'LP Lead (Inquiry)')
        self.assertFalse(self.Party.with_user(self.sales2).search([('id', '=', party.id)]))
        employee = new_test_user(self.env, 'lp_emp', 'base.group_user')
        self.assertFalse(self.Party.with_user(employee).search([('id', '=', party.id)]))

    def test_confidential_project_through_lead(self):
        """看得到來源諮詢就看得到該列，但案名留空，也不能修改。"""
        lead = self._lead(user=self.sales)
        party = lead.party_ids
        secret = self.env['project.project'].with_user(self.user).create({
            'name': 'LP Secret', 'project_ref': 'LP-9', 'privacy_visibility': 'followers'})
        hidden = self.Party.with_user(self.user).create({
            'project_id': secret.id, 'contact_name': 'Hidden', 'role_id': self.buyer.id})
        lead.sudo().project_id = secret
        self.assertEqual(party.project_id, secret)
        self.env.invalidate_all()
        party = party.with_user(self.sales)
        self.assertFalse(lead.project_party_ids, '掛到機密專案後，由商機也看不到')
        self.assertFalse(self.Party.with_user(self.sales).search([('id', 'in', (party | hidden).ids)]))
        with self.assertRaises(AccessError):
            party.read(['project_id', 'role_id'])
        with self.assertRaises(AccessError):
            party.note = 'x'
        with self.assertRaises(AccessError):
            lead.write({'project_party_ids': [Command.create({'contact_name': 'n', 'role_id': self.buyer.id})]})
        own = self._lead(user=self.sales).party_ids
        with self.assertRaises(AccessError):
            own.with_user(self.sales).project_id = secret
        self.assertEqual(own.with_user(self.sales).action_open_source()['res_model'], 'crm.lead')
        self.assertEqual(party.with_user(self.user).action_open_source()['res_model'], 'project.project')

    def test_project_form_without_sales_rights(self):
        manager = new_test_user(self.env, 'lp_pm', 'base.group_user,project.group_project_manager')
        _lead, project = self._engaged()
        self.env.invalidate_all()
        self.assertEqual(project.with_user(manager).lead_count, 0)
        with Form(project.with_user(manager)) as form:
            form.name = 'Renamed'
        project.invalidate_recordset()
        self.assertEqual(project.with_user(self.user).lead_count, 1)

    def test_relation_diagram_hides_confidential_project(self):
        lead = self._lead(user=self.sales)
        secret = self.env['project.project'].with_user(self.user).create({
            'name': 'LP Secret', 'privacy_visibility': 'followers'})
        lead.sudo().project_id = secret
        self.env['mail.activity.transfer.config'].sudo().with_context(active_test=False).search(
            [('model_id.model', '=', 'crm.lead')]).active = True
        # 看得到全部商機與全部專案的人：正向對照
        boss = new_test_user(
            self.env, 'lp_boss', 'project.group_project_manager,sales_team.group_sale_salesman_all_leads')
        for user, seen in ((boss, True), (self.sales, False)):
            for kwargs in ({'partner_id': self.alice.id}, {'project_id': secret.id},
                           {'res_model': 'crm.lead', 'res_id': lead.id}):
                self.env.invalidate_all()
                tree = str(self.env['mail.activity'].with_user(user).get_relation_tree(**kwargs))
                self.assertEqual('LP Secret' in tree, seen, kwargs)

    # ------------------------------------------------------------ 獨立審查重現的問題
    def _secret(self, **vals):
        """受邀成員才看得到的專案；self.sales 沒有受邀。"""
        project = self.env['project.project'].with_user(self.user).create({
            'name': 'LP Secret', 'privacy_visibility': 'employees', 'partner_id': self.alice.id,
            'project_type_id': self.type.id, 'user_id': self.user.id, **vals})
        project.privacy_visibility = 'followers'
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(project.with_user(self.sales)._filtered_access('read'), '前提：沒受邀看不到')
        return project

    def _rows(self, project):
        self.env.invalidate_all()
        return {(row.partner_id, row.contact_name, row.is_main) for row in project.sudo().party_ids}

    def test_customer_change_does_not_reach_hidden_project(self):
        """P9 (a)：只改自己諮詢的客戶，不可動到看不到的案件。"""
        lead = self._lead(user=self.sales)
        secret = self._secret()
        lead.sudo().project_id = secret
        before = self._rows(secret)
        self.assertEqual(len(before), 1)
        lead.with_user(self.sales).partner_id = self.bob
        self.assertEqual(lead.sudo().partner_id, self.bob)
        self.assertEqual(self._rows(secret), before)

    def test_new_lead_does_not_reach_hidden_project(self):
        """P9 (b)：以 API 新增或改寫諮詢，指定看不到的案件也不可寫進去。"""
        secret = self._secret(project_type_id=False)
        before = self._rows(secret)
        self._lead(user=self.sales, partner_id=self.bob.id, project_id=secret.id)
        self.assertEqual(self._rows(secret), before)
        self.assertFalse(secret.sudo().project_type_id, '類型也不可帶過去')
        lead = self._lead(user=self.sales, partner_id=self.bob.id)
        self.env['mail.activity'].with_user(self.sales).create({
            'res_model_id': self.env['ir.model']._get_id('crm.lead'), 'res_id': lead.id, 'summary': 'Mine',
            'user_id': self.sales.id})
        lead.project_id = False  # 原本有專案時，搬移工時那一步就會因為看不到新專案而擋下
        lead.write({'project_id': secret.id})
        self.assertEqual(self._rows(secret), before)
        self.assertFalse(secret.sudo().next_activity_id, '待辦也不可掛過去')
        self.Party.with_user(self.sales).create({
            'lead_id': lead.id, 'contact_name': 'Sneaky', 'role_id': self.buyer.id})
        self.assertEqual(self._rows(secret), before)

    def test_confirmed_order_still_links(self):
        """確認訂單回填專案時，業務看得到但不能修改該專案，關係人與待辦仍要帶過去。"""
        if 'project_id' not in self.env['sale.order']._fields:
            self.skipTest('sale_project not installed')
        lead = self._lead(user=self.sales, partner_id=self.bob.id)
        todo = self.env['mail.activity'].with_user(self.sales).create({
            'res_model_id': self.env['ir.model']._get_id('crm.lead'), 'res_id': lead.id, 'summary': 'Call',
            'user_id': self.sales.id})
        project = self.env['project.project'].with_user(self.user).create({
            'name': 'LP Delivery', 'privacy_visibility': 'employees', 'allow_timesheets': True})
        self.assertFalse(project.with_user(self.sales).has_access('write'))
        order = self.env['sale.order'].create({
            'partner_id': self.bob.id, 'opportunity_id': lead.id, 'project_id': project.id, 'user_id': self.sales.id})
        order.with_user(self.sales).action_confirm()
        self.env.invalidate_all()
        self.assertEqual(lead.sudo().project_id, project)
        self.assertEqual(project.party_ids.partner_id, self.bob)
        self.assertEqual(todo.sudo().project_id, project)

    def test_onchange_does_not_reveal_hidden_project(self):
        """P3：表單試算不可拿到看不到的案件的類型、負責人、階段。"""
        self.env.ref('base.group_user').implied_ids |= self.env.ref('project.group_project_stages')
        stage = self.env['project.project.stage'].create({'name': 'LP Stage'})
        secret = self._secret(stage_id=stage.id)
        names = ('project_type_id', 'user_id', 'project_stage_id', 'display_source', 'source_ref', 'stage_label')
        spec = {'project_id': {}, 'lead_id': {}, **{
            name: {'fields': {'display_name': {}}} if name.endswith('_id') else {} for name in names}}

        def values(user, **vals):
            self.env.invalidate_all()
            result = self.Party.with_user(user).onchange({}, [], spec)['value']
            result.update(self.Party.with_user(user).onchange(vals, list(vals), spec)['value'])
            return {name: result.get(name) for name in names}
        self.assertFalse([value for value in values(self.sales, project_id=secret.id).values() if value])
        seen = values(self.user, project_id=secret.id)
        self.assertEqual((seen['project_type_id']['id'], seen['project_stage_id']['id']), (self.type.id, stage.id))
        hidden_lead = self._lead()
        self.assertFalse([value for value in values(self.sales2, lead_id=hidden_lead.id).values() if value])
        # 正常寫入仍存正確值，不受寫入者權限影響
        lead = self._lead(user=self.sales)
        lead.sudo().project_id = secret
        self.env.invalidate_all()
        self.assertEqual(secret.sudo().party_ids.project_type_id, self.type)
        self.assertEqual(secret.sudo().party_ids.user_id, self.user)
        self.assertEqual(secret.sudo().party_ids.project_stage_id, stage)

    def test_open_todos_follow_to_the_case(self):
        """W5：掛在諮詢上、還沒有專案的未完成待辦，立案後跟著到案件，成為下一步。"""
        lead = self._lead(team_id=self.env['crm.team'].create({'name': 'LP no presales'}).id)
        lead.project_id = False
        Activity = self.env['mail.activity'].with_user(self.user)
        target = {'res_model_id': self.env['ir.model']._get_id('crm.lead'), 'res_id': lead.id, 'user_id': self.user.id}
        todo, done = Activity.create([{**target, 'summary': 'Open'}, {**target, 'summary': 'Finished'}])
        other = Activity.create({**target, 'res_id': self._lead().id, 'summary': 'Other lead'})
        done.sudo()._action_done()
        self.assertFalse(todo.project_id)
        lead.action_engage()
        self.env.invalidate_all()
        self.assertEqual(todo.project_id, lead.project_id)
        self.assertEqual(lead.project_id.next_activity_id, todo)
        self.assertFalse(done.project_id, '已完成的不動')
        self.assertFalse(other.project_id)

    def test_copy_engaged_inquiry(self):
        """W7：複製已立案的諮詢不可接到舊案；共用的售前專案照舊保留。"""
        lead, project = self._engaged()
        before = self._rows(project)
        copied = lead.copy({'partner_id': self.bob.id})
        self.assertFalse(copied.has_project)
        self.assertEqual(copied.project_id, self.presales)
        self.assertEqual(self._rows(project), before)
        self.assertEqual(copied.party_ids.partner_id, self.bob, '新諮詢只帶自己的客戶')
        self.assertEqual(copied.project_type_id, self.type)
        self.assertEqual(self._lead().copy().project_id, self.presales)

    def test_delete_project_returns_parties(self):
        """W8：刪除案件，諮詢的關係人回到諮詢；只在案件登錄的一起刪除。"""
        lead = self._lead()
        lead.write({'party_ids': [Command.create({'contact_name': 'From inquiry', 'role_id': self.buyer.id})]})
        rows = lead.party_ids
        lead.action_engage()
        project = lead.project_id
        second = self._lead(partner_id=self.bob.id)
        second.project_id = project
        own = self.Party.with_user(self.user).create({
            'project_id': project.id, 'contact_name': 'From project', 'role_id': self.buyer.id})
        project.unlink()
        self.env.invalidate_all()
        self.assertEqual(lead.party_ids, rows)
        self.assertEqual(len(lead.party_ids.filtered('is_main')), 1)
        self.assertEqual(second.party_ids.partner_id, self.bob)
        self.assertFalse(own.exists())
        self.assertEqual(rows.project_type_id, self.type, '案由改回取自諮詢')

    def test_unlinked_inquiry_does_not_show_old_project(self):
        """W9：解除案件後，諮詢不顯示也不能改舊案的關係人。"""
        lead, project = self._engaged()
        old = project.party_ids
        lead.project_id = False
        self.env.invalidate_all()
        self.assertFalse(lead.party_ids & old)
        self.assertEqual(lead.party_ids.partner_id, self.alice, '諮詢自己的委任人')
        for command in (Command.delete(old.id), Command.unlink(old.id), Command.update(old.id, {'note': 'x'}),
                        Command.link(old.id)):
            with self.assertRaises(UserError), self.cr.savepoint():
                lead.write({'party_ids': [command]})
        lead.write({'party_ids': [Command.delete(lead.party_ids.id)]})
        self.assertFalse(lead.party_ids)
        self.assertTrue(old.exists())
        self.assertFalse(old.note)
        self.assertEqual(project.party_ids, old)

    def test_change_customer_and_add_same_person(self):
        """W10：同一次存檔換客戶，又手動把同一人加為委任人。"""
        lead, project = self._engaged()
        row = {'partner_id': self.bob.id, 'role_id': self.client_role.id, 'note': 'typed'}
        lead.write({'partner_id': self.bob.id, 'project_party_ids': [Command.create(row)]})
        added = project.party_ids.filtered(lambda p: p.partner_id == self.bob)
        self.assertEqual((len(added), added.note), (1, 'typed'))
        open_lead = self._lead()
        open_lead.write({'partner_id': self.bob.id, 'party_ids': [Command.create(row)]})
        self.assertEqual(len(open_lead.party_ids.filtered(lambda p: p.partner_id == self.bob)), 1)

    def test_notes_do_not_name_confidential_projects(self):
        """搬移工時的備註留在商機上，看得到商機的人都看得到。"""
        for privacy, shown in (('employees', True), ('followers', False)):
            lead = self._lead(user=self.sales)
            project = self.env['project.project'].create({
                'name': 'LP Target', 'privacy_visibility': privacy, 'allow_timesheets': False})
            lead.sudo().project_id = project
            body = ' '.join(lead.message_ids.mapped('body'))
            self.assertIn('Timesheet migration skipped', body)
            self.assertEqual('LP Target' in body, shown, privacy)

    # ------------------------------------------------------------ 沒有使用專案類型的客戶：與原本相同
    def _stop_using_types(self):
        self.env['dobtor.project.type'].with_context(active_test=False).search([]).active = False
        self.assertFalse(self.env['dobtor.project.type'].with_user(self.sales)._is_in_use())

    def _plain_lead(self, **vals):
        return self._lead(project_type_id=False, **vals)

    def test_without_types_copy_keeps_project(self):
        self._stop_using_types()
        lead = self._plain_lead()
        lead.action_create_project_from_lead()
        copied = lead.copy({'partner_id': self.bob.id})
        self.assertEqual(copied.project_id, lead.project_id, '原本就會沿用')
        self.assertFalse(lead.project_id.party_ids)

    def test_without_types_unassigned_todos_stay(self):
        self._stop_using_types()
        lead = self._plain_lead()
        target = {'res_model_id': self.env['ir.model']._get_id('crm.lead'), 'res_id': lead.id, 'user_id': self.user.id}
        free, presales = self.env['mail.activity'].with_user(self.user).create([
            {**target, 'summary': 'No project'}, {**target, 'summary': 'Presales', 'project_id': self.presales.id}])
        lead.action_create_project_from_lead()
        self.assertFalse(free.project_id, '原本就不搬')
        self.assertEqual(presales.project_id, lead.project_id, '掛在舊專案上的照舊搬')

    def test_archived_types_still_protect_existing_cases(self):
        """類型全部停用後，用過關係人的舊案仍不可被複製出來的商機動到。"""
        lead, project = self._engaged()
        self._stop_using_types()
        before = self._rows(project)
        copied = lead.copy({'partner_id': self.bob.id})
        self.assertNotEqual(copied.project_id, project)
        self.assertEqual(self._rows(project), before)

    def test_in_use_without_access_to_types(self):
        """讀不到專案類型的業務，也要得到正確的判斷。"""
        lead = self._lead(user=self.sales)
        project = self.env['project.project'].create({'name': 'LP Own', 'privacy_visibility': 'employees'})
        todo = self.env['mail.activity'].with_user(self.sales).create({
            'res_model_id': self.env['ir.model']._get_id('crm.lead'), 'res_id': lead.id,
            'summary': 'Call', 'user_id': self.sales.id})
        self.env['ir.model.access'].search([('model_id.model', '=', 'dobtor.project.type')]).active = False
        self.env.registry.clear_cache()
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(self.env['dobtor.project.type'].with_user(self.sales).has_access('read'))
        lead.project_id = project
        self.assertEqual(todo.project_id, project)
        self.assertEqual(lead.copy().project_id, self.presales)

    def test_delete_nothing(self):
        """沒有紀錄可刪時，不可因為沒有刪除權而出錯。"""
        self.assertTrue(self.env['project.project'].with_user(self.sales).browse().unlink())
