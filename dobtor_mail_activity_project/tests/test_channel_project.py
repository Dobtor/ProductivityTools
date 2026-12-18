# -*- coding: utf-8 -*-

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval


@tagged('post_install', '-at_install')
class TestChannelProject(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))

        def user(login, groups='base.group_user,project.group_project_user', **kw):
            return new_test_user(cls.env, login=login, email='%s@example.com' % login, groups=groups, **kw)

        cls.staff = user('channel_staff')
        cls.colleague = user('channel_colleague')
        cls.manager = user('channel_manager', 'base.group_user,project.group_project_manager')
        cls.customer = cls.env['res.partner'].create({'name': 'Customer Chen'})
        Project = cls.env['project.project']
        cls.p1 = Project.create({'name': 'Sale A', 'partner_id': cls.customer.id, 'privacy_visibility': 'employees'})
        cls.p2 = Project.create({'name': 'Sale B', 'partner_id': cls.customer.id, 'privacy_visibility': 'employees'})
        cls.secret = Project.create({'name': 'Secret C', 'privacy_visibility': 'followers'})
        cls.secret.message_subscribe(partner_ids=cls.staff.partner_id.ids)

    def _channel(self, *members, **vals):
        partners = self.env['res.partner'].union(*[m.partner_id if m._name == 'res.users' else m for m in members])
        return self.env['discuss.channel'].with_user(self.staff).create({
            'name': 'Talk', 'channel_type': 'group',
            'channel_member_ids': [Command.create({'partner_id': p.id}) for p in partners], **vals,
        })

    # ---------------- 說明 ----------------
    def test_description_line_follows_links(self):
        channel = self._channel(self.customer, description='Call after 5pm')
        channel.write({'project_ids': [Command.link(self.p1.id)]})
        self.assertEqual(channel.description, 'Call after 5pm \nLinked projects: Sale A')
        channel.write({'project_ids': [Command.link(self.p2.id)]})
        self.assertEqual(channel.description, 'Call after 5pm \nLinked projects: Sale A, Sale B')
        channel.write({'project_ids': [Command.clear()]})
        self.assertEqual(channel.description, 'Call after 5pm')

    def test_unlinked_channel_is_untouched(self):
        channel = self._channel(self.customer, description='Linked projects: typed by hand ')
        channel.write({'description': 'Anything \n else '})
        self.assertEqual(channel.description, 'Anything \n else ')
        self.assertFalse(channel.project_line)

    def test_user_edits_are_kept(self):
        channel = self._channel(self.customer, project_ids=[Command.link(self.p1.id)])
        self.assertEqual(channel.description, 'Linked projects: Sale A')
        # 在那一行前後加字
        channel.channel_change_description('Before\nLinked projects: Sale A\nAfter')
        channel.write({'project_ids': [Command.set(self.p2.ids)]})
        self.assertEqual(channel.description, 'Before\nLinked projects: Sale B\nAfter')
        # 對話上方的輸入框會把換行吃掉
        channel.channel_change_description('Before Linked projects: Sale B')
        self.assertEqual(channel.description, 'Before Linked projects: Sale B')
        channel.write({'project_ids': [Command.clear()]})
        self.assertEqual(channel.description, 'Before')

    def test_line_comes_back_when_removed_or_altered(self):
        channel = self._channel(self.customer, project_ids=[Command.link(self.p1.id)])
        channel.channel_change_description('Mine')
        self.assertEqual(channel.description, 'Mine \nLinked projects: Sale A')
        channel.channel_change_description('Mine \nLinked projects: Sale')
        self.assertEqual(channel.description, 'Mine \nLinked projects: Sale A')

    def test_line_is_replaced_across_languages(self):
        channel = self._channel(self.customer, project_ids=[Command.link(self.p1.id)])
        channel.sudo().with_context(skip_project_line=True).write(
            {'description': 'Hi\n連結專案：Sale A', 'project_line': '連結專案：Sale A'})
        channel.write({'project_ids': [Command.link(self.p2.id)]})
        self.assertEqual(channel.description, 'Hi\nLinked projects: Sale A, Sale B')

    def test_renaming_or_deleting_a_project_updates_the_line(self):
        channel = self._channel(self.customer, project_ids=[Command.set((self.p1 | self.p2).ids)])
        self.p1.with_user(self.manager).name = 'Renamed'
        self.assertEqual(channel.description, 'Linked projects: Renamed, Sale B')
        self.p1.with_user(self.manager).unlink()
        self.assertEqual(channel.description, 'Linked projects: Sale B')

    # ---------------- 機密 ----------------
    def test_confidential_project_never_reaches_the_description(self):
        channel = self._channel(self.colleague, self.customer, description='Hi')
        channel.write({'project_ids': [Command.set((self.p1 | self.secret).ids)]})
        self.assertEqual(channel.sudo().project_ids, self.p1 | self.secret)
        self.assertEqual(channel.description, 'Hi \nLinked projects: Sale A')
        # 專案改為機密後，原本寫的名稱要消失
        self.p1.with_user(self.manager).privacy_visibility = 'followers'
        self.assertEqual(channel.description, 'Hi')

    def test_channel_form_hides_confidential_links(self):
        channel = self._channel(self.colleague, project_ids=[Command.set((self.p1 | self.secret).ids)])
        spec = {'description': {}, 'project_ids': {'fields': {'display_name': {}}}}
        self.env.invalidate_all()
        for action in (lambda c: c.web_read(spec), lambda c: c.web_save({'description': 'Edited'}, spec)):
            data = action(channel.with_user(self.colleague))[0]
            self.assertEqual([p['display_name'] for p in data['project_ids']], ['Sale A'])
            self.assertNotIn('Secret', data['description'])
        self.env.invalidate_all()
        data = channel.with_user(self.staff).web_read(spec)[0]
        self.assertEqual({p['display_name'] for p in data['project_ids']}, {'Sale A', 'Secret C'})
        # 看不到的人存檔不會把連結弄丟
        self.assertEqual(channel.sudo().project_ids, self.p1 | self.secret)

    def test_cannot_link_an_unreadable_project(self):
        channel = self._channel(self.colleague)
        with self.assertRaises(AccessError):
            channel.with_user(self.colleague).write({'project_ids': [Command.link(self.secret.id)]})

    def test_member_of_another_company_hides_the_project(self):
        company = self.env['res.company'].create({'name': 'Other Co'})
        outsider = new_test_user(
            self.env, login='channel_outsider', email='outsider@example.com',
            groups='base.group_user', company_id=company.id, company_ids=[Command.set(company.ids)])
        self.p1.company_id = self.env.company
        channel = self._channel(project_ids=[Command.set((self.p1 | self.p2).ids)])
        self.assertEqual(channel.description, 'Linked projects: Sale A, Sale B')
        channel.add_members(outsider.partner_id.ids)
        self.assertEqual(channel.description, 'Linked projects: Sale B')

    def test_portal_member_only_sees_own_projects(self):
        portal = new_test_user(self.env, login='channel_portal', email='portal@example.com', groups='base.group_portal')
        channel = self._channel(portal, project_ids=[Command.link(self.p1.id)])
        self.assertFalse(channel.description)
        self.p1.with_user(self.manager).partner_id = portal.partner_id
        self.assertEqual(channel.description, 'Linked projects: Sale A')

    def test_public_channel_does_not_name_projects(self):
        channel = self._channel(channel_type='channel', project_ids=[Command.link(self.p1.id)])
        self.assertEqual(channel.description, 'Linked projects: Sale A')
        channel.sudo().group_public_id = False
        channel._refresh_project_line()
        self.assertFalse(channel.description)

    # ---------------- 專案端 ----------------
    def test_project_opens_its_conversations(self):
        self.assertEqual(self.p1.with_user(self.staff).channel_count, 0)
        channel = self._channel(self.customer, project_ids=[Command.link(self.p1.id)])
        project = self.p1.with_user(self.staff)
        self.assertEqual(project.channel_count, 1)
        self.assertEqual(project.action_open_channels()['params'], {'active_id': 'discuss.channel_%d' % channel.id})
        # 不是成員的同事看不到這個群組對話
        self.env.invalidate_all()
        self.assertEqual(self.p1.with_user(self.colleague).channel_count, 0)
        second = self._channel(self.customer, project_ids=[Command.link(self.p1.id)])
        self.env.invalidate_all()
        domain = project.action_open_channels()['domain']
        self.assertEqual(self.env['discuss.channel'].search(domain), channel | second)
        self.assertEqual(project.channel_count, 2)
        self.assertFalse(self.p1.copy().channel_ids)

    def test_linking_from_the_project(self):
        channel = self._channel(self.manager)
        self.p1.with_user(self.manager).write({'channel_ids': [Command.link(channel.id)]})
        self.assertEqual(channel.project_ids, self.p1)
        self.assertEqual(channel.description, 'Linked projects: Sale A')
        private = self._channel(self.colleague)
        with self.assertRaises(AccessError):
            self.p1.with_user(self.manager).write({'channel_ids': [Command.link(private.id)]})

    # ---------------- 沒有使用時畫面不變 ----------------
    def _form_visible(self, channel):
        """(連結專案, 建議專案) 在頻道設定表單上看不看得到。"""
        form = Form(channel.with_user(self.staff), view='mail.discuss_channel_view_form')
        values = dict(form._get_eval_context())
        arch = form._view['tree']
        nodes = (arch.xpath("//field[@name='project_ids']")[0], arch.xpath("//group[@name='suggested_projects']")[0])
        return tuple(not safe_eval(node.get('invisible') or 'False', values) for node in nodes)

    def test_hidden_until_used(self):
        self.env['dobtor.project.type'].search([]).active = False
        channel = self._channel(self.colleague, self.customer)
        self.assertTrue(channel.suggested_project_ids)
        self.assertEqual(self._form_visible(channel), (False, False), '沒有專案類型、也沒有連結')
        channel.project_ids = self.p1
        self.assertEqual(self._form_visible(channel), (True, True), '這個頻道已有連結')
        other = self._channel(self.customer)
        self.assertEqual(self._form_visible(other), (False, False), '別的頻道不受影響')
        project_type = self.env['dobtor.project.type'].create({'name': 'T'})
        self.env.invalidate_all()
        self.assertEqual(self._form_visible(other), (True, True), '公司有使用專案類型')
        project_type.active = False
        self.env.invalidate_all()
        self.assertEqual(self._form_visible(other), (False, False), '停用的類型不算')

    # ---------------- 建議 ----------------
    def test_suggestions_need_a_single_customer(self):
        channel = self._channel(self.colleague, self.customer)
        self.assertEqual(channel.suggested_project_ids, self.p1 | self.p2)
        self.p1.with_user(self.staff).with_context(link_channel_id=channel.id).action_link_channel()
        self.assertEqual(channel.project_ids, self.p1)
        self.assertEqual(channel.suggested_project_ids, self.p2)
        self.p2.sudo().stage_id = self.env['project.project.stage'].create({'name': 'Closed', 'fold': True})
        self.env.invalidate_all()
        self.assertFalse(channel.suggested_project_ids, "finished projects are not suggested")
        self.p2.sudo().stage_id = False
        self.env.invalidate_all()
        channel.add_members(self.env['res.partner'].create({'name': 'Second customer'}).ids)
        self.assertFalse(channel.suggested_project_ids)
