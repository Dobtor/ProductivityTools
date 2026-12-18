# -*- coding: utf-8 -*-
import re

from lxml import etree

from odoo.fields import Command
from odoo.tests.common import Form, TransactionCase, new_test_user, tagged

MODULE = 'dobtor_land_administration_agent.'
# 地政畫面不可出現的字樣；英文原文與中文都查
FORBIDDEN = re.compile(r'opportunit|\btasks?\b|\bprojects?\b|\bleads?\b|商機|任務|專案|項目', re.I)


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
        cls.land = {'land_ui': True}

    def _todo(self, record=None, **kw):
        return self.env['mail.activity'].create({
            'summary': 'Collect', 'user_id': self.user.id,
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
            'res_model_id': self.env['ir.model']._get_id(record._name) if record else False,
            'res_id': record.id if record else False, **kw}).with_user(self.user)

    # ---------------- 用語 ----------------
    def _visible_terms(self, xmlid, lang):
        """畫面上看得到的字：標籤（沒給就是欄位名稱）、欄位說明、按鈕、提示與內文。"""
        view = self.env.ref(MODULE + xmlid)
        Model = self.env[view.model].with_user(self.user).with_context(lang=lang, land_ui=True)
        arch = etree.fromstring(Model.get_view(view.id, view.type)['arch'])
        terms = []

        def walk(node, model):
            if not isinstance(node.tag, str) or '1' in (
                    node.get('invisible'), node.get('column_invisible')):
                return
            # 看板：templates 以外的欄位只是載入資料
            if node.tag == 'field' and node.getparent().tag == 'kanban':
                return
            terms.extend(filter(None, (node.get(key) for key in (
                'string', 'help', 'placeholder', 'title', 'confirm', 'data-tooltip'))))
            terms.extend(filter(str.strip, [node.text or ''] + [child.tail or '' for child in node]))
            comodel = model
            if node.tag == 'field' and node.get('name') in model._fields:
                info = model.fields_get([node.get('name')], ['string', 'help', 'relation'])
                info = info.get(node.get('name'), {})
                if not node.get('string') and view.type != 'kanban':
                    terms.append(info.get('string'))
                if view.type != 'search':  # 搜尋欄位的說明不會顯示
                    terms.append(info.get('help') or '')
                if info.get('relation'):
                    comodel = model.env[info['relation']]
            for child in node:
                walk(child, comodel)

        walk(arch, Model)
        return [term for term in terms if term]

    def test_no_generic_wording(self):
        self.env['res.lang']._activate_lang('zh_TW')
        for xmlid in ('land_todo_view_kanban', 'land_todo_view_list', 'land_todo_view_form',
                      'land_todo_view_search', 'land_delegate_view_form', 'land_done_wizard_view_form'):
            for lang in ('en_US', 'zh_TW'):
                with self.subTest(view=xmlid, lang=lang):
                    terms = self._visible_terms(xmlid, lang)
                    self.assertGreater(len(terms), 5)
                    self.assertFalse([term for term in terms if FORBIDDEN.search(term)])

    def test_wording_check_can_fail(self):
        """檢查本身有效：一般的交辦視圖會被抓到。"""
        generic = self.env.ref('dobtor_mail_activity_project.mail_activity_create_wizard_view_form_delegate')
        self.env['ir.model.data'].create({
            'module': MODULE[:-1], 'name': 'x_generic_view', 'model': 'ir.ui.view', 'res_id': generic.id})
        self.assertTrue(any(FORBIDDEN.search(t) for t in self._visible_terms('x_generic_view', 'en_US')))

    def test_related_document_wording(self):
        lead = self.env['crm.lead'].create({'name': 'Ask', 'user_id': self.user.id})
        todos = {'Step / Prepare': self._todo(self.step), 'Case / L900001 Case One': self._todo(self.case),
                 'Consultation / Ask': self._todo(lead)}
        for expected, todo in todos.items():
            plain = todo.res_document_display
            self.assertNotEqual(plain, expected)
            self.assertEqual(todo.with_context(**self.land).res_document_display, expected)
            self.assertEqual(todo.res_document_display, plain, "other screens keep their wording")

    # ---------------- 每週待辦 ----------------
    def test_action_pins_the_compact_board(self):
        action = self.env.ref(MODULE + 'action_land_todo')
        self.env.company.dobtor_activity_card_mode = 'standard'
        views = dict((mode, view_id) for view_id, mode in action.views)
        arch = self.env['mail.activity'].with_user(self.user).get_view(views['kanban'], 'kanban')['arch']
        self.assertIn('o_activity_compact_card', arch)
        self.assertEqual(self.env['ir.ui.view'].browse(views['form']), self.env.ref(MODULE + 'land_todo_view_form'))

    def test_native_views_stay_default(self):
        for view_type in ('kanban', 'list', 'form', 'search'):
            view = self.env['ir.ui.view'].browse(self.env['ir.ui.view'].default_view('mail.activity', view_type))
            self.assertFalse((view.xml_id or '').startswith(MODULE), view_type)
        for model in ('mail.activity.create.wizard', 'mail.activity.done.wizard'):
            view = self.env['ir.ui.view'].browse(self.env['ir.ui.view'].default_view(model, 'form'))
            self.assertFalse((view.xml_id or '').startswith(MODULE), model)

    def test_done_window_keeps_land_wording(self):
        todo = self._todo(self.step)
        land_view = self.env.ref(MODULE + 'land_done_wizard_view_form').id
        action = todo.with_context(**self.land).action_done_wizard()
        self.assertEqual(action['views'][0][0], land_view)
        wizard = self.env[action['res_model']].with_user(self.user).with_context(**action['context']).create({})
        self.assertEqual(wizard.res_display, 'Step / Prepare')
        following = wizard.action_done_and_schedule_next()
        self.assertFalse(todo.active)
        self.assertEqual(following['views'][0][0], self.env.ref(MODULE + 'land_delegate_view_form').id)
        form = Form(self.env[following['res_model']].with_user(self.user).with_context(**following['context']),
                    view=following['views'][0][0])
        self.assertEqual((form.project_id, form.task_id), (self.case, self.step))
        self.assertFalse(self._todo(self.step).action_done_wizard()['views'][0][0], "the to-do app is unchanged")

    def test_next_todo_of_a_consultation_stays_on_it(self):
        lead = self.env['crm.lead'].create(
            {'name': 'Ask', 'user_id': self.user.id, 'partner_id': self.customer.id})
        action = self._todo(lead).with_context(**self.land)._continue_todo_action()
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
        self.assertEqual(case.with_context(**self.land).action_delegate_activity()['views'][0][0], land_view)
        self.assertEqual(self.step.with_user(self.user).with_context(**self.land)
                         .action_delegate_activity()['views'][0][0], land_view)

    def test_new_button(self):
        action = self.env['mail.activity'].with_user(self.user).action_land_new_todo()
        form = Form(self.env[action['res_model']].with_user(self.user).with_context(**action['context']),
                    view=action['views'][0][0])
        form.summary = 'Order stamps'
        todo = self.env['mail.activity'].browse(form.save().action_create_todo()['infos']['activity_id'])
        self.assertFalse(todo.res_model or todo.project_id)

    def test_conversation_wording(self):
        """LINE 對話沒有 land_ui：承辦同仁，而且連結的都有案由，才用地政視窗。"""
        land_view = self.env.ref(MODULE + 'land_delegate_view_form').id
        channel = self.env['discuss.channel'].with_user(self.user).create({
            'name': 'LINE talk', 'channel_type': 'group',
            'channel_member_ids': [Command.create({'partner_id': p.id})
                                   for p in (self.customer, self.other.partner_id)],
            'project_ids': [Command.link(self.case.id)]})
        message = channel.message_post(body='Hello', message_type='comment')

        def view(user):
            return message.with_user(user).action_create_activity_from_message()['views'][0][0]

        self.assertEqual(channel.description, 'Linked cases: L900001 Case One')
        self.assertEqual(view(self.user), land_view)
        self.assertNotEqual(view(self.other), land_view)
        channel.write({'project_ids': [Command.link(self.plain.id)]})
        self.assertEqual(channel.description, 'Linked projects: L900001 Case One, Ordinary')
        self.assertNotEqual(view(self.user), land_view)
        channel.write({'project_ids': [Command.clear()]})
        self.assertFalse(view(self.user), "no linked case: the original window")
