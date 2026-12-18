# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.mail.tools.discuss import Store


@tagged('post_install', '-at_install')
class TestPartnerProjects(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.user = new_test_user(
            cls.env, 'pp_user', 'base.group_user,project.group_project_user,base.group_partner_manager,base.group_allow_export')
        cls.manager = new_test_user(
            cls.env, 'pp_mgr', 'base.group_user,project.group_project_manager,base.group_partner_manager,base.group_allow_export')
        cls.roles = cls.env['project.party.role'].create([{'name': n} for n in ('Buyer', 'Seller', 'Donor')])
        cls.company, cls.other = cls.env['res.partner'].create([
            {'name': 'PP Company', 'is_company': True}, {'name': 'PP Other'}])
        cls.person = cls.env['res.partner'].create({'name': 'PP Person', 'parent_id': cls.company.id})
        cls.projects = cls.env['project.project'].with_user(cls.manager).create([
            {'name': f'PP {i}', 'privacy_visibility': 'employees'} for i in range(3)])
        cls.secret = cls.env['project.project'].with_user(cls.manager).create(
            {'name': 'PP Secret', 'project_ref': 'SEC-9', 'privacy_visibility': 'followers'})
        cls.Party = cls.env['project.party']

    def _party(self, project, partner, role, **vals):
        return self.Party.create({
            'project_id': project.id, 'partner_id': partner.id, 'role_id': role.id, **vals})

    def test_three_projects_three_roles(self):
        for project, role in zip(self.projects, self.roles):
            self._party(project, self.person, role)
        self._party(self.projects[0], self.other, self.roles[1])
        person = self.person.with_user(self.user)
        self.assertEqual(person.party_count, 3)
        action = person.action_view_related_projects()
        rows = self.Party.with_user(self.user).search(action['domain'])
        self.assertEqual(rows.role_id, self.roles)
        self.assertEqual(set(rows.mapped('display_source')), {'PP 0', 'PP 1', 'PP 2'})

    def test_company_includes_contacts(self):
        self._party(self.projects[0], self.person, self.roles[0])
        self._party(self.projects[1], self.company, self.roles[0])
        self.assertEqual(self.company.with_user(self.user).party_count, 2)
        self.assertEqual(self.person.with_user(self.user).party_count, 1, '個人不含公司的')
        self.assertEqual(self.other.with_user(self.user).party_count, 0)

    def test_confidential_not_counted_nor_searchable(self):
        party = self._party(self.secret, self.person, self.roles[0])
        self.env.invalidate_all()
        person = self.person.with_user(self.user)
        self.assertEqual(person.party_count, 0)
        self.assertFalse(self.Party.with_user(self.user).search(person.action_view_related_projects()['domain']))
        with self.assertRaises(AccessError):
            party.with_user(self.user).export_data(['display_source', 'source_ref', 'role_id'])
        self.assertEqual(self.person.with_user(self.manager).party_count, 1)
        self.assertEqual(
            party.with_user(self.manager).export_data(['source_ref'])['datas'], [['SEC-9']])

    def test_overview_search_group_and_no_create(self):
        linked = self._party(self.projects[0], self.person, self.roles[0])
        named = self.Party.create({
            'project_id': self.projects[1].id, 'contact_name': 'PP Counterpart', 'role_id': self.roles[1].id})
        Party = self.Party.with_user(self.user)
        arch = Party.get_view(self.env.ref('dobtor_mail_activity_project.project_party_view_list').id, 'list')['arch']
        self.assertIn('create="0"', arch)
        for term, expected in (('Counterpart', named), ('PP Person', linked)):
            domain = ['|', ('partner_id', 'ilike', term), ('contact_name', 'ilike', term)]
            self.assertEqual(Party.search(domain), expected)
        self.assertEqual(Party.search([('project_id', 'ilike', 'PP 1')]), named)
        groups = dict(Party._read_group([('project_id', 'in', self.projects.ids)], ['role_id'], ['__count']))
        self.assertEqual(groups, {self.roles[0]: 1, self.roles[1]: 1})
        self.assertEqual(linked.action_open_source()['res_id'], self.projects[0].id)

    def test_group_by_stage(self):
        stage = self.env['project.project.stage'].create({'name': 'PP Stage'})
        self.user.groups_id += self.env.ref('project.group_project_stages')
        party = self._party(self.projects[0], self.person, self.roles[0])
        self.projects[0].sudo().stage_id = stage
        groups = self.Party.with_user(self.user)._read_group([('id', '=', party.id)], ['project_stage_id'])
        self.assertEqual(groups, [(stage,)])

    def test_merge_contacts_keeps_all_roles(self):
        project = self.projects[0]
        keep = self._party(project, self.other, self.roles[0], note='1/2')
        duplicate = self._party(project, self.person, self.roles[0], note='Agent', is_main=True)
        second_role = self._party(project, self.person, self.roles[1])
        elsewhere = self._party(self.projects[1], self.person, self.roles[0])
        self.env['base.partner.merge.automatic.wizard'].create({})._merge(
            (self.person | self.other).ids, self.other)
        self.assertFalse(duplicate.exists())
        self.assertFalse(self.person.exists())
        self.assertTrue(keep.is_main)
        self.assertEqual(keep.note, '1/2; Agent')
        self.assertEqual((keep | second_role | elsewhere).exists().partner_id, self.other)
        self.assertEqual(len((keep | second_role | elsewhere).exists()), 3, '其他角色與專案不可遺失')


@tagged('post_install', '-at_install')
class TestChatterWithoutTimesheet(TransactionCase):
    """沒有工時權限的人也要能打開有待辦的單據（聊天區會讀取待辦的全部欄位）。"""

    def test_chatter_activity(self):
        user = new_test_user(self.env, 'no_timesheet', 'base.group_user')
        partner = self.env['res.partner'].create({'name': 'Chatter'})
        activity = partner.activity_schedule('mail.mail_activity_data_todo', summary='Call', user_id=user.id)
        self.env.invalidate_all()
        activity = activity.with_user(user)
        self.assertFalse(self.env['account.analytic.line'].with_user(user).has_access('read'))
        with self.assertRaises(AccessError):
            activity.read(['timesheet_ids'])
        data = Store(activity).get_result()['mail.activity'][0]
        self.assertEqual(data['summary'], 'Call')
        self.assertNotIn('timesheet_ids', data)
        # 有權限的人讀到的內容不變
        self.assertIn('timesheet_ids', activity.sudo().read()[0])
