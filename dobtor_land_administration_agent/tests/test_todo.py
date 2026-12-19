# -*- coding: utf-8 -*-
from lxml import etree

from odoo.fields import Command
from odoo.tests.common import Form, TransactionCase, new_test_user, tagged

MODULE = 'dobtor_land_administration_agent.'


@tagged('post_install', '-at_install')
class TestLandTodo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.user = new_test_user(
            cls.env, login='land_todo_user', email='land_todo_user@example.com',
            groups='base.group_user,%sgroup_land_user' % MODULE)
        cls.other = new_test_user(
            cls.env, login='land_todo_other', email='land_todo_other@example.com',
            groups='base.group_user,project.group_project_user')
        case_type = cls.env['dobtor.project.type'].create({'name': 'Sale'})
        cls.customer = cls.env['res.partner'].create({'name': 'Client'})
        cls.case, cls.plain = cls.env['project.project'].create([
            {'name': 'Case One', 'project_ref': 'L900001', 'project_type_id': case_type.id,
             'partner_id': cls.customer.id, 'user_id': cls.user.id, 'privacy_visibility': 'employees'},
            {'name': 'Ordinary', 'user_id': cls.user.id, 'privacy_visibility': 'employees'}])
        cls.step = cls.env['project.task'].create({'name': 'Prepare', 'project_id': cls.case.id})

    def _todo(self, record=None, **kw):
        return self.env['mail.activity'].create({
            'summary': 'Collect', 'user_id': self.user.id,
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
            'res_model_id': self.env['ir.model']._get_id(record._name) if record else False,
            'res_id': record.id if record else False, **kw}).with_user(self.user)

    # ---------------- 用語 ----------------
    def test_related_document_wording(self):
        lead = self.env['crm.lead'].create({'name': 'Ask', 'user_id': self.user.id})
        for expected, record in (('Step / Prepare', self.step), ('Case / L900001 Case One', self.case),
                                 ('Consultation / Ask', lead)):
            todo = self._todo(record)
            self.assertEqual(todo.res_document_display, expected)
            action = todo.action_postpone_wizard()
            wizard = self.env[action['res_model']].with_user(self.user).with_context(**action['context']).new({})
            self.assertEqual(wizard.res_display, expected)

    def test_names_typed_by_users_are_kept(self):
        self.case.name = 'Project / Task Force'
        self.assertEqual(self._todo(self.case).res_document_display, 'Case / L900001 Project / Task Force')

    # ---------------- 每週待辦 ----------------
    def test_action_pins_the_compact_board(self):
        action = self.env.ref(MODULE + 'action_land_todo')
        self.env.company.dobtor_activity_card_mode = 'standard'
        views = dict((mode, view_id) for view_id, mode in action.views)
        arch = self.env['mail.activity'].with_user(self.user).get_view(views['kanban'], 'kanban')['arch']
        self.assertIn('o_activity_compact_card', arch)
        self.assertEqual(self.env['ir.ui.view'].browse(views['form']), self.env.ref(MODULE + 'land_todo_view_form'))

    def test_every_entry_opens_the_land_form(self):
        """我的待辦、未指派、沒有指定視圖的彈窗，開到的都是同一張表單；本來的功能都在。"""
        Activity = self.env['mail.activity'].with_user(self.user)
        for name in ('mail_activity_view_form_schedule', 'mail_activity_view_form_unassigned', None):
            view_id = self.env.ref('dobtor_mail_activity.' + name).id if name else False
            arch = etree.fromstring(Activity.get_view(view_id, 'form')['arch'])
            self.assertTrue(arch.xpath("//button[@name='action_open_case']"), name)
            for button in ('action_transfer_activity', 'action_merge_into', 'action_open_relation', 'action_done_wizard'):
                self.assertTrue(arch.xpath("//button[@name='%s']" % button), button)
        kanban = self.env.ref('dobtor_mail_activity.mail_activity_view_kanban_schedule').id
        self.assertIn('o_activity_compact_card', Activity.get_view(kanban, 'kanban')['arch'])
        # 待辦清單等其他視圖不換
        listing = self.env.ref('dobtor_mail_activity.mail_activity_view_list_created')
        self.assertEqual(Activity.get_view(listing.id, 'list')['id'], listing.id)

    def test_schedule_next_keeps_the_case(self):
        todo = self._todo(self.step)
        action = todo.action_done_wizard()
        wizard = self.env[action['res_model']].with_user(self.user).with_context(**action['context']).create({})
        following = wizard.action_done_and_schedule_next()
        self.assertFalse(todo.active)
        self.assertEqual(following['views'][0][0], self.env.ref(MODULE + 'land_delegate_view_form').id)
        form = Form(self.env[following['res_model']].with_user(self.user).with_context(**following['context']),
                    view=following['views'][0][0])
        self.assertEqual((form.project_id, form.task_id), (self.case, self.step))

    def test_next_todo_of_a_consultation_stays_on_it(self):
        lead = self.env['crm.lead'].create(
            {'name': 'Ask', 'user_id': self.user.id, 'partner_id': self.customer.id})
        action = self._todo(lead)._continue_todo_action()
        form = Form(self.env[action['res_model']].with_user(self.user).with_context(**action['context']),
                    view=action['views'][0][0])
        created = form.save().action_create_todo()
        self.assertEqual(created, {'type': 'ir.actions.client', 'tag': 'soft_reload'})
        self.assertEqual(self.env['mail.activity'].search_count(
            [('res_model', '=', 'crm.lead'), ('res_id', '=', lead.id)]), 2)

    # ---------------- 交辦視窗 ----------------
    def test_delegate_from_case(self):
        case = self.case.with_user(self.user)
        land_view = self.env.ref(MODULE + 'land_delegate_view_form').id
        self.assertEqual(case.action_delegate_activity()['views'][0][0], land_view)
        self.assertEqual(self.step.with_user(self.user)
                         .action_delegate_activity()['views'][0][0], land_view)

    def test_new_button(self):
        action = self.env['mail.activity'].with_user(self.user).action_land_new_todo()
        form = Form(self.env[action['res_model']].with_user(self.user).with_context(**action['context']),
                    view=action['views'][0][0])
        form.summary = 'Order stamps'
        todo = self.env['mail.activity'].browse(form.save().action_create_todo()['infos']['activity_id'])
        self.assertFalse(todo.res_model or todo.project_id)

    def test_conversation(self):
        """對話連結的是案件就開交辦視窗，所有內部同仁都一樣；沒有連結就是原本的建立待辦。"""
        land_view = self.env.ref(MODULE + 'land_delegate_view_form').id
        channel = self.env['discuss.channel'].with_user(self.user).create({
            'name': 'LINE talk', 'channel_type': 'group',
            'channel_member_ids': [Command.create({'partner_id': p.id})
                                   for p in (self.customer, self.other.partner_id)],
            'project_ids': [Command.link(self.case.id)]})
        message = channel.message_post(body='Hello', message_type='comment')
        self.assertEqual(channel.description, 'Linked cases: L900001 Case One')
        for user in (self.user, self.other):
            view = message.with_user(user).action_create_activity_from_message()['views'][0][0]
            self.assertEqual(view, land_view)
        channel.write({'project_ids': [Command.clear()]})
        self.assertFalse(message.with_user(self.user).action_create_activity_from_message()['views'][0][0])
