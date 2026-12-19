# -*- coding: utf-8 -*-
import re

from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo.addons.mail.tools.discuss import Store

from .common import without_land_terms

L = 'dobtor_land_administration_agent.'
FORBIDDEN = re.compile(r'opportunit|\blead|\btasks?\b|\bprojects?\b|next meeting|商機|任務|專案|潛在客戶|下次面試', re.I)


def land_ui_words(env, view, siblings=()):
    """畫面上使用者看得到的文字：和網頁一樣用 get_views 取得編譯後的 arch 與欄位資訊，
    沒有自訂標籤、提示時，畫面會顯示欄位原文，所以一併收集。"""
    views = [(v.id, v.type) for v in (view, *siblings)]
    result = env[view.model].get_views(views)
    fields_info = {model: info['fields'] for model, info in result['models'].items()}
    words = []

    def walk(node, model, hidden):
        if not isinstance(node.tag, str):
            return
        hidden = hidden or node.get('invisible') in ('1', 'True') or node.get('column_invisible') in ('1', 'True')
        child_model = model
        if not hidden:
            words.extend(node.get(name) for name in (
                'string', 'title', 'placeholder', 'help', 'confirm', 'aria-label') if node.get(name))
            words.extend(text for text in (node.text, node.tail) if text and text.strip())
        info = fields_info.get(model, {}).get(node.get('name')) if node.tag == 'field' else None
        if info:
            if not hidden and view.type != 'kanban':
                if not node.get('string') and not node.get('nolabel'):
                    words.append(info['string'])
                if not node.get('help') and info.get('help'):
                    words.append(info['help'])
            child_model = info.get('relation') or model
        for child in node:
            walk(child, child_model, hidden)

    walk(etree.fromstring(result['views'][view.type]['arch']), view.model, False)
    return words


@tagged('post_install', '-at_install')
class TestConsult(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.user = new_test_user(cls.env, 'land_consult', f'base.group_user,{L}group_land_user')
        cls.manager = new_test_user(cls.env, 'land_consult_mgr', f'base.group_user,{L}group_land_manager')
        cls.type = cls.env['dobtor.project.type'].search([], limit=1) \
            or cls.env['dobtor.project.type'].create({'name': 'Sale'})
        cls.client_role = cls.env['project.party.role'].search([('code', '=', 'client')], limit=1)
        cls.buyer = cls.env['project.party.role'].create({'name': 'LC Buyer'})
        cls.partner = cls.env['res.partner'].create({'name': 'LC Client', 'phone': '02-1234'})
        cls.form_view = cls.env.ref(L + 'consult_view_form')

    def _consult(self, **vals):
        return self.env['crm.lead'].with_user(self.user).with_context(land_ui=True).create({
            'name': 'LC Consult', 'type': 'opportunity', 'partner_id': self.partner.id,
            'project_type_id': self.type.id, **vals})

    def _form(self, record=None):
        record = record if record is not None else self.env['crm.lead'].with_user(self.user).with_context(
            default_type='opportunity', land_ui=True)
        return Form(record, view=self.form_view)

    # ------------------------------------------------------------ 表單
    def test_reception_minimum(self):
        with self._form() as form:
            form.name = 'Walk-in'
            form.phone = '0900-000-001'
        lead = form.record
        self.assertEqual((lead.phone, lead.user_id), ('0900-000-001', self.user))
        self.assertFalse(lead.partner_id or lead.party_ids)
        with self._form(lead) as form:
            form.partner_id = self.partner
        self.assertEqual(lead.party_ids.partner_id, self.partner)
        self.assertEqual(lead.party_ids.role_id, self.client_role)
        self.assertTrue(lead.party_ids.is_main)

    def test_name_is_required(self):
        with self.assertRaises(AssertionError), self._form() as form:
            form.phone = '0900'

    def test_visit_record(self):
        lead = self._consult()
        lead.team_id = lead.team_id or self.env['crm.team'].search([], limit=1)
        names = [prop['name'] for prop in lead.read(['lead_properties'])[0]['lead_properties']]
        self.assertIn('land_consult_channel', names)
        lead.lead_properties = {**dict(lead.lead_properties), 'land_meeting_room': 'A1'}
        self.assertEqual(lead.lead_properties['land_meeting_room'], 'A1')

    # ------------------------------------------------------------ 按鈕
    def test_engage_from_form(self):
        lead = self._consult()
        with self._form(lead) as form:
            with form.party_ids.new() as line:
                line.contact_name = 'LC Counterpart'
                line.role_id = self.buyer
        action = lead.action_engage()
        self.assertEqual((action['res_model'], action['res_id']), ('project.project', lead.project_id.id))
        self.assertEqual(len(lead.project_id.party_ids), 2)
        with self._form(lead) as form:
            with form.project_party_ids.new() as line:
                line.contact_name = 'LC Later'
                line.role_id = self.buyer
        self.assertIn('LC Later', lead.project_id.party_ids.mapped('contact_name'))
        count = self.env['project.project'].search_count([])
        lead.action_engage()
        self.assertEqual(self.env['project.project'].search_count([]), count)

    def test_engage_needs_client_and_type(self):
        for name in ('partner_id', 'project_type_id'):
            lead = self._consult(**{name: False})
            with self.assertRaises(UserError) as error:
                lead.action_engage()
            self.assertFalse(FORBIDDEN.search(str(error.exception)))
            self.assertFalse(lead.has_project)

    def test_not_engaged(self):
        lead = self._consult()
        party = lead.party_ids
        reason = self.env['crm.lost.reason'].create({'name': 'Too far'})
        action = self.env['ir.actions.act_window'].with_user(self.user)._for_xml_id('crm.crm_lead_lost_action')
        self.env[action['res_model']].with_user(self.user).with_context(default_lead_ids=lead.ids).create(
            {'lost_reason_id': reason.id}).action_lost_reason_apply()
        self.assertFalse(lead.active)
        self.assertEqual(lead.lost_reason_id, reason)
        # 關係人總表仍查得到，點開的是地政諮詢表單
        self.assertEqual(self.env['project.party'].with_user(self.user).search([('id', '=', party.id)]), party)
        opened = party.with_user(self.user).with_context(land_ui=True).action_open_source()
        self.assertEqual((opened['res_model'], opened['res_id']), ('crm.lead', lead.id))
        self.assertEqual(opened['views'], [(self.form_view.id, 'form')])
        self.assertEqual(self._form(lead).name, 'LC Consult')

    def test_meeting_prefills_client(self):
        lead = self._consult()
        context = lead.action_schedule_meeting()['context']
        self.assertEqual(context['default_opportunity_id'], lead.id)
        self.assertIn(self.partner.id, context['default_partner_ids'])
        self.assertFalse(lead.meeting_display_date)
        self.env['calendar.event'].with_user(self.user).create({
            'name': 'Meet', 'opportunity_id': lead.id, 'start': '2030-01-02 02:00:00', 'stop': '2030-01-02 03:00:00'})
        lead.invalidate_recordset()
        self.assertTrue(lead.meeting_display_date)

    def test_quotation_three_states(self):
        lead = self._consult()
        new = lead.action_sale_quotations_new()
        self.assertEqual(new['context']['default_partner_id'], self.partner.id)
        self.assertEqual(new['context']['default_opportunity_id'], lead.id)
        self.assertFalse(lead.quotation_count)
        order = self.env['sale.order'].with_user(self.user).with_context(new['context']).create({})
        self.assertEqual((order.partner_id, order.opportunity_id), (self.partner, lead))
        lead.invalidate_recordset()
        self.assertEqual(lead.quotation_count, 1)
        self.assertEqual(lead.action_view_sale_quotation()['res_id'], order.id)
        order.sudo().action_confirm()
        lead.invalidate_recordset()
        self.assertEqual((lead.quotation_count, lead.sale_order_count), (0, 1))
        self.assertEqual(lead.action_view_sale_order()['res_id'], order.id)

    def test_button_conditions(self):
        arch = etree.fromstring(self.env['crm.lead'].with_user(self.user).get_view(self.form_view.id, 'form')['arch'])
        for name, invisible in (
                ('action_sale_quotations_new', 'not id or quotation_count'),
                ('action_view_sale_quotation', 'not quotation_count'),
                ('action_view_sale_order', 'not sale_order_count'),
                ('action_schedule_meeting', 'not id')):
            self.assertEqual(arch.xpath(f"//button[@name='{name}']/@invisible"), [invisible])

    # ------------------------------------------------------------ 看板、搜尋、原生畫面
    def test_kanban_has_no_sales_buttons(self):
        view = self.env.ref(L + 'consult_view_kanban')
        kanban = etree.fromstring(self.env['crm.lead'].with_user(self.user).get_view(view.id, 'kanban')['arch'])
        self.assertEqual(kanban.get('group_create'), '0')
        self.assertEqual(kanban.get('quick_create'), '0')
        self.assertFalse(kanban.get('js_class'))

    def test_search_by_party_name(self):
        view = self.env.ref(L + 'consult_view_search')
        arch = etree.fromstring(self.env['crm.lead'].with_user(self.user).get_view(view.id, 'search')['arch'])
        expression = ' '.join(arch.xpath("//field[@name='name']/@filter_domain")[0].split())
        lead, other = self._consult(), self._consult(name='LC Other')
        lead.party_ids = [Command.create({'contact_name': 'LC Wang', 'role_id': self.buyer.id})]
        search = self.env['crm.lead'].with_user(self.user).search
        domain = eval(expression, {'self': 'LC Wang'})  # noqa: S307 - 自家視圖的 domain
        self.assertEqual(search(domain), lead)
        lead.action_engage()
        other.project_id = lead.project_id
        self.assertEqual(search(domain), lead | other, '立案後同一案件的諮詢都找得到')

    def test_one_set_of_screens(self):
        """所有內部使用者、從哪裡開都是地政諮詢畫面。"""
        sales = new_test_user(self.env, 'lc_sales', 'base.group_user,sales_team.group_sale_salesman')
        lead = self._consult().sudo()
        lead.user_id = sales
        for user in (self.user, sales):
            Lead = self.env['crm.lead'].with_user(user)
            for view_type in ('form', 'kanban', 'list', 'search'):
                self.assertEqual(
                    Lead.get_view(view_type=view_type)['id'], self.env.ref(f'{L}consult_view_{view_type}').id, view_type)
            self.assertEqual(lead.with_user(user)._get_open_lead_action()['views'], [(self.form_view.id, 'form')])

    def test_menus_and_role_rights(self):
        def names(user):
            return [menu['name'] for menu in self.env['ir.ui.menu'].with_user(user).load_web_menus(False).values()]
        for name in ('Consultations', 'Parties'):
            self.assertIn(name, names(self.user))
        self.assertNotIn('Party Roles', names(self.user))
        self.assertIn('Party Roles', names(self.manager))
        with self.assertRaises(AccessError):
            self.buyer.with_user(self.user).name = 'x'
        self.buyer.with_user(self.manager).name = 'LC Renamed'

    # ------------------------------------------------------------ 用語
    def test_chatter_wording(self):
        for lead in (self._consult(), self._consult(name='LC Lost')):
            if lead.name == 'LC Lost':
                lead.action_set_lost()
                lead.action_unarchive()
            else:
                lead.action_engage()
            self.env.flush_all()
            self.cr.precommit.run()
            texts = [f'{m.subtype_id.description or ""} {m.body}' for m in lead.sudo().message_ids]
            self.assertTrue(texts)
            self.assertFalse([text for text in texts if FORBIDDEN.search(text)])

    def test_open_with_todo(self):
        """承辦沒有工時權限，也要能打開有待辦的諮詢。"""
        lead = self._consult()
        activity = lead.activity_schedule(
            'mail.mail_activity_data_todo', summary='LC Todo', user_id=self.user.id)
        self.env.invalidate_all()
        data = Store(activity.with_user(self.user)).get_result()['mail.activity'][0]
        self.assertEqual(data['summary'], 'LC Todo')

    def test_wording(self):
        views = [self.env.ref(L + name) for name in (
            'consult_view_form', 'consult_view_kanban', 'consult_view_list', 'consult_view_search',
            'party_view_list', 'party_view_search')]
        views.append(self.env.ref('dobtor_mail_activity_project.project_party_role_view_list'))
        for lang in ('en_US', 'zh_TW'):
            if lang not in dict(self.env['res.lang'].get_installed()):
                continue
            env = self.env(user=self.user, context={'lang': lang})
            consult = self.env.ref(L + 'consult_view_list')
            for view in views:
                # 諮詢動作一次載入三種視圖，和網頁相同
                siblings = [consult] if view.model == 'crm.lead' and view != consult else []
                bad = [word for word in land_ui_words(env, view, siblings) if FORBIDDEN.search(word)]
                self.assertFalse(bad, f'{lang} {view.name}')
            for name in ('consult_action', 'party_action', 'party_role_action'):
                action = env['ir.actions.act_window']._for_xml_id(L + name)
                self.assertFalse(FORBIDDEN.search(f"{action['name']} {action['help'] or ''}"), name)
        # 指定原生商機清單時，開到的也是諮詢，欄位名稱與提示都不再有商機
        native = self.env.ref('crm.crm_case_tree_view_oppor')
        result = self.env['crm.lead'].with_user(self.user).get_views([(native.id, 'list')])
        self.assertEqual(result['views']['list']['id'], self.env.ref(L + 'consult_view_list').id)
        self.assertEqual(result['models']['crm.lead']['fields']['name']['string'], 'Consultation')
        self.assertFalse([w for w in land_ui_words(self.env(user=self.user), native) if FORBIDDEN.search(w)])
        # 反向：關掉用語替換，同一個設定頁就會被抓到，確認檢查真的有作用
        settings = self.env.ref('crm.res_config_settings_view_form')
        self.assertFalse([w for w in land_ui_words(self.env, settings) if FORBIDDEN.search(w)])
        with without_land_terms(self.env):
            self.assertTrue([w for w in land_ui_words(self.env, settings) if FORBIDDEN.search(w)])
