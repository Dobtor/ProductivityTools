# -*- coding: utf-8 -*-
"""舊系統差異分析第 1、2 階段＋原生收費設定。"""
import base64
import unittest
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, freeze_time, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

MODULE = 'dobtor_land_administration_agent.'


@tagged('post_install', '-at_install')
class TestCaseRecords(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.handler = new_test_user(cls.env, login='rec_handler', email='rec_handler@example.com',
                                    tz='Asia/Taipei', groups=MODULE + 'group_land_user')
        cls.other = new_test_user(cls.env, login='rec_other', email='rec_other@example.com',
                                  tz='Asia/Taipei', groups=MODULE + 'group_land_user')
        cls.manager = new_test_user(cls.env, login='rec_manager', email='rec_manager@example.com',
                                    tz='Asia/Taipei', groups=MODULE + 'group_land_manager')
        cls.sale = cls.env.ref(MODULE + 'case_type_sale')
        cls.client = cls.env['res.partner'].create({'name': '陳美玲'})
        cls.sequence = cls.env.ref(MODULE + 'sequence_case_ref')

    def _case(self, name='Case', user=None, **vals):
        return self.env['project.project'].with_user(user or self.handler).create({
            'name': name, 'project_type_id': self.sale.id, 'partner_id': self.client.id, **vals})

    # ------------------------------------------------------------------ 編號
    def test_case_number_monthly(self):
        """卷號＝L＋年月＋3 碼，每月從 001 起算；手動填的舊卷號照用。"""
        nov = self._case('Nov 1', date_engaged=date(2031, 11, 3))
        nov2 = self._case('Nov 2', date_engaged=date(2031, 11, 28))
        dec = self._case('Dec 1', date_engaged=date(2031, 12, 1))
        self.assertEqual((nov.project_ref, nov2.project_ref, dec.project_ref), ('L203111001', 'L203111002', 'L203112001'))
        self._case('Typed', project_ref='L203111003')
        self.assertEqual(self._case('Nov 4', date_engaged=date(2031, 11, 5)).project_ref, 'L203111004', '跳過手動輸入的舊卷號')
        old = self._case('Old', project_ref='L202606001')
        self.assertEqual(old.project_ref, 'L202606001')
        ranges = self.sequence.date_range_ids.filtered(lambda r: r.date_from.year == 2031)
        self.assertTrue(all((r.date_to - r.date_from).days <= 31 for r in ranges), '只建月區間，不會冒出原生的年區間')
        internal = self.env['project.project'].create({'name': 'No case type'})
        self.assertFalse(internal.project_ref, '沒有案由的不是案件，不取號')

    def test_months_kept_ahead_and_admin_choice_respected(self):
        with freeze_time('2032-03-15'):
            self.env['ir.sequence']._land_cron_extend()
        months = {(r.date_from.year, r.date_from.month) for r in self.sequence.date_range_ids}
        self.assertIn((2032, 3), months)
        self.assertIn((2034, 2), months, '預建 24 個月')
        # 管理者改成年區間後，排程不再補月區間
        self.sequence.date_range_ids.unlink()
        self.env['ir.sequence.date_range'].create(
            {'sequence_id': self.sequence.id, 'date_from': date(2040, 1, 1), 'date_to': date(2040, 12, 31)})
        with freeze_time('2040-05-01'):
            self.env['ir.sequence']._land_cron_extend()
        self.assertEqual(len(self.sequence.date_range_ids), 1)

    def test_client_number(self):
        """主要委託人有當事人編號（原生「參考」欄）；已有的不換，搜尋得到。"""
        case = self._case()
        self.assertTrue(case.partner_id.ref)
        number = case.partner_id.ref
        self._case('Second')
        self.assertEqual(self.client.ref, number)
        kept = self.env['res.partner'].create({'name': 'Imported', 'ref': '26851'})
        self._case('Imported', partner_id=kept.id)
        self.assertEqual(kept.ref, '26851')
        self.assertIn(kept.id, [row[0] for row in self.env['res.partner'].name_search('26851')])

    def test_numbering_menu_only_land_sequences(self):
        Sequence = self.env['ir.sequence'].with_user(self.manager)
        action = self.env.ref(MODULE + 'numbering_action')
        self.assertEqual(set(Sequence.search(safe_eval(action.domain)).mapped('code')),
                         {'dobtor_land.case_ref', 'dobtor_land.client_ref'})
        Sequence.browse(self.sequence.id).padding = 4
        self.env['ir.sequence'].with_user(self.manager).browse(self.sequence.id).date_range_ids[:1].number_next_actual = 5
        with self.assertRaises(AccessError):
            self.env['ir.sequence'].with_user(self.handler).browse(self.sequence.id).padding = 3
        # 只限修改：原生取號照常（曾讓管理者開的報價單單號變成「New」）
        self.assertTrue(self.env['ir.sequence'].with_user(self.manager).next_by_code('sale.order'))
        other = self.env['ir.sequence'].search([('code', '=', 'sale.order')], limit=1)
        with self.assertRaises(AccessError):
            other.with_user(self.manager).padding = 9

    # ------------------------------------------------------------------ 案件欄位
    def test_closing_and_engagement(self):
        case = self._case(date_engaged=date(2026, 11, 3))
        self.assertEqual(case.intake_user_id, self.handler)
        self.assertEqual(case.date_engaged, date(2026, 11, 3))
        closed = self.env.ref(MODULE + 'case_stage_closed')
        case.with_user(self.manager).stage_id = closed
        self.assertTrue(case.land_date_closed)
        self.assertEqual(case.land_closed_user_id, self.manager)
        case.with_user(self.manager).stage_id = self.env.ref(MODULE + 'case_stage_archived')
        self.assertEqual(case.land_closed_user_id, self.manager, '歸檔不改結案人')
        case.with_user(self.manager).stage_id = self.env.ref(MODULE + 'case_stage_running')
        self.assertFalse(case.land_date_closed, '重新辦理就清掉')

    def test_related_cases_both_ways(self):
        first, second = self._case('First'), self._case('Second')
        first.related_case_ids = [Command.link(second.id)]
        self.assertIn(first, second.related_case_ids)
        first.related_case_ids = [Command.unlink(second.id)]
        self.assertFalse(second.related_case_ids)

    def test_properties_and_correspondence(self):
        case = self._case()
        party = case.party_ids[:1]
        prop = self.env['land.case.property'].with_user(self.handler).create({
            'project_id': case.id, 'kind': 'land', 'city': '新北市', 'district': '板橋區', 'section': '光華',
            'number': '287', 'area': 53, 'share': '1/4', 'owner_party_id': party.id})
        self.assertIn('287', prop.display_name)
        attachment = self.env['ir.attachment'].with_user(self.handler).create({
            'name': 'notice.pdf', 'datas': base64.b64encode(b'%PDF-1.4')})
        record = self.env['land.case.correspondence'].with_user(self.handler).create({
            'project_id': case.id, 'type_id': self.env.ref(MODULE + 'correspondence_type_correction').id,
            'agency': '板橋地政事務所', 'reference': '板資字第 123 號', 'attachment_ids': [Command.link(attachment.id)]})
        self.assertEqual((attachment.res_model, attachment.res_id), ('project.project', case.id), '附檔掛到案件')
        self.assertEqual(case.land_document_count, 1)
        self.assertEqual(record.direction, 'in')
        # 機密案件沒受邀的人看不到
        case.with_user(self.manager).privacy_visibility = 'followers'
        self.assertFalse(self.env['land.case.property'].with_user(self.other).search([('id', '=', prop.id)]))
        self.assertFalse(self.env['land.case.correspondence'].with_user(self.other).search([('id', '=', record.id)]))

    def test_documents_action(self):
        case = self._case()
        action = case.action_land_documents()
        self.assertEqual(action['search_view_id'][0], self.env.ref(MODULE + 'land_document_view_search').id, '依文件類別分組要用這個搜尋畫面')
        self.env[action['res_model']].with_user(self.handler).with_context(action['context']).create({
            'name': 'deed.pdf', 'datas': base64.b64encode(b'x'),
            'land_category_id': self.env.ref(MODULE + 'document_category_deed').id})
        self.assertEqual(self.env['ir.attachment'].search_count(action['domain']), 1)

    def test_handover_moves_todos(self):
        case = self._case(user_id=self.handler.id, assistant_id=self.handler.id)
        todo = case.activity_schedule('mail.mail_activity_data_todo', summary='Call client', user_id=self.handler.id)
        other_todo = case.activity_schedule('mail.mail_activity_data_todo', summary='Not mine', user_id=self.manager.id)
        wizard = self.env['land.case.handover.wizard'].with_user(self.handler).with_context(
            case.action_land_handover()['context']).create({'to_user_id': self.other.id, 'note': '休假'})
        wizard.action_hand_over()
        self.assertEqual(case.user_id, self.other)
        self.assertEqual(todo.user_id, self.other)
        self.assertEqual(other_todo.user_id, self.manager, '別人的待辦不動')
        log = case.handover_ids
        self.assertEqual((log.from_user_id, log.to_user_id, log.todo_count, log.note), (self.handler, self.other, 1, '休假'))

    def test_new_master_data(self):
        for xmlid in ('activity_type_errand', 'activity_type_visitor', 'activity_type_seal', 'activity_type_handover',
                      'party_role_39', 'correspondence_type_submit', 'document_category_deed'):
            self.assertTrue(self.env.ref(MODULE + xmlid).exists(), xmlid)


@tagged('post_install', '-at_install')
class TestCaseMoney(TransactionCase):
    """收費與零用金：原生報價單、發票、付款、分析帳戶。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        if not cls.env.company.chart_template:
            raise unittest.SkipTest('這個資料庫沒有會計科目表')
        cls.env.company._land_setup_accounting()
        cls.manager = new_test_user(cls.env, login='money_manager', email='money_manager@example.com',
                                    tz='Asia/Taipei', groups=MODULE + 'group_land_manager')
        cls.client = cls.env['res.partner'].create({'name': '和泰興業'})
        cls.case = cls.env['project.project'].with_user(cls.manager).create({
            'name': '抵押權設定', 'project_type_id': cls.env.ref(MODULE + 'case_type_mortgage_create').id,
            'partner_id': cls.client.id})
        cls.petty = cls.env['account.account']._land_petty_cash_accounts()

    def test_setup_once_and_respects_changes(self):
        self.assertEqual(len(self.petty), 1)
        self.assertEqual(self.petty.with_context(lang='zh_TW').name, '代收款—當事人零用金')
        self.petty.name = 'Renamed by the office'
        self.env.company._land_setup_accounting()
        self.assertEqual(len(self.env['account.account']._land_petty_cash_accounts()), 1)
        self.assertEqual(self.petty.name, 'Renamed by the office', '只建一次，不覆蓋事務所的修改')
        product = self.env.ref(MODULE + 'land_product_petty_cash')
        self.assertEqual(product.with_company(self.env.company).property_account_income_id, self.petty)
        self.assertTrue(self.env.ref(MODULE + 'land_journal_petty_cash_%d' % self.env.company.id).type == 'cash')
        bank = self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', self.env.company.id)], limit=1)
        if bank:
            self.assertIn('支票', bank.inbound_payment_method_line_ids.mapped('name'))
        self.assertTrue(self.manager.has_group('analytic.group_analytic_accounting'), '管理者記零用金時要選案件')
        self.assertTrue(self.manager.has_group('account.group_account_user'), '管理者要看得到日記帳分錄明細才能記零用金支出')

    def test_analytic_account_name(self):
        """既有的分析帳戶（工時模組建的、名稱＝案件名）補上卷號；改卷號跟著改；會計改過的名稱改卷號時不動。"""
        account = self.case._land_ensure_analytic_account()
        account.name = self.case.name
        self.case._land_ensure_analytic_account()
        self.assertEqual(account.name, '%s %s' % (self.case.project_ref, self.case.name))
        if 'zh_TW' in dict(self.env['res.lang'].get_installed()):
            self.assertEqual(account.with_context(lang='zh_TW').name, account.name, '中文畫面也是新名稱')
        self.case.project_ref = 'L209901001'
        self.assertEqual(account.name, 'L209901001 %s' % self.case.name)
        account.name = '和泰抵押權（會計自訂）'
        self.case.project_ref = 'L209901002'
        self.assertEqual(account.name, '和泰抵押權（會計自訂）')
        self.case.name = '抵押權設定（二胎）'  # 原生改名一律同步帳戶名稱，補上卷號
        self.assertEqual(account.name, 'L209901002 抵押權設定（二胎）')

    def test_quotation_confirm_links_case_account(self):
        """報價確認：案件沒有分析帳戶就建；明細帶案件的分析帳戶，發票原生跟著帶。"""
        self.case.account_id = False
        lead = self.env['crm.lead'].create({'name': 'Lead', 'partner_id': self.client.id, 'project_id': self.case.id})
        service = self.env['product.product'].create({'name': '抵押權設定', 'type': 'service', 'list_price': 5000,
                                                      'invoice_policy': 'order', 'taxes_id': [Command.clear()]})
        order = self.env['sale.order'].with_user(self.manager).create({
            'partner_id': self.client.id, 'opportunity_id': lead.id,
            'order_line': [Command.create({'product_id': service.id, 'product_uom_qty': 2})]})
        self.assertNotEqual(order.name, 'New', '管理者開的報價單要取到原生單號')
        order.action_confirm()
        account = self.case.account_id
        self.assertTrue(account)
        self.assertEqual(account.name, '%s %s' % (self.case.project_ref, self.case.name))
        self.assertEqual(account.partner_id, self.client)
        self.assertEqual(order.order_line.analytic_distribution, {str(account.id): 100})
        invoice = order._create_invoices()
        self.assertEqual(invoice.invoice_line_ids.analytic_distribution, {str(account.id): 100})
        invoice.action_post()
        self.case.invalidate_recordset()
        self.assertEqual((self.case.land_sale_order_count, self.case.land_invoice_count), (1, 1))
        self.assertEqual(self.case.land_unpaid_amount, 10000)
        self.assertIn(order, self.env['sale.order'].search(self.case.action_land_quotations()['domain']))

    def test_petty_cash_balance(self):
        """預收零用金發票＋代墊支出 → 案件與客戶的零用金餘額；負數＝事務所墊付。"""
        account = self.case._land_ensure_analytic_account()
        product = self.env.ref(MODULE + 'land_product_petty_cash').product_variant_id
        prepay = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.client.id,
            'invoice_line_ids': [Command.create({'product_id': product.id, 'price_unit': 3000,
                                                 'analytic_distribution': {str(account.id): 100}})]})
        prepay.action_post()
        self.assertEqual(prepay.invoice_line_ids.account_id, self.petty)
        journal = self.env.ref(MODULE + 'land_journal_petty_cash_%d' % self.env.company.id)
        spend = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': journal.id, 'line_ids': [
                Command.create({'account_id': self.petty.id, 'partner_id': self.client.id, 'debit': 3080,
                                'name': '登記費＋書狀費（棋心）', 'analytic_distribution': {str(account.id): 100}}),
                Command.create({'account_id': journal.default_account_id.id, 'credit': 3080, 'name': '登記費'})]})
        spend.action_post()
        self.case.invalidate_recordset()
        self.assertEqual(self.case.land_petty_cash_balance, -80, '預收 3,000、支出 3,080，事務所墊付 80')
        list_view = self.case.action_land_petty_cash()['views'][0][0]
        self.assertIn('amount', self.env['ir.ui.view'].browse(list_view).arch, '清單要看得到金額，不是工時')
        action = self.env['project.project']._land_action_petty_cash_by_client()
        lines = self.env['account.move.line'].search(action['domain'] + [('partner_id', '=', self.client.id)])
        self.assertEqual(sum(lines.mapped('balance')), 80)
        unpaid = self.env['project.project']._land_action_unpaid_fees()
        self.assertTrue(self.env['account.move'].search(unpaid['domain']))
        self.assertEqual(unpaid['display_name'], 'Unpaid Fees')
