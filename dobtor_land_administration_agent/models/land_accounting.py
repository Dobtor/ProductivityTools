# -*- coding: utf-8 -*-
"""收費與零用金用 Odoo 原生的報價單、發票、付款、分析帳戶，不另外設計。

這裡只建「預設」：科目、零用金現金日記帳、支票付款方式、「預收零用金」服務項目。
分析帳戶權限只給地政管理者（groups.xml）：給所有員工的話，承辦會看得到別人的工時。
都只建一次（以 ir.model.data 記住），之後事務所改名、改代號、刪除都不會被升級蓋回。
"""
from odoo import api, models

MODULE = 'dobtor_land_administration_agent'
# key: (建議代號, 科目類型, 可沖銷, 英文, 中文)
ACCOUNTS = {
    'petty_cash': ('225210', 'liability_current', False, "Clients' petty cash held", '代收款—當事人零用金'),
    'withholding': ('127100', 'asset_current', False, 'Prepaid tax withheld by clients', '預付稅款—扣繳'),
    'bank_fee': ('613500', 'expense', False, 'Bank charges', '銀行手續費'),
    'cheque': ('118200', 'asset_current', True, 'Cheques awaiting clearance', '支票待兌現'),
}


class AccountAccount(models.Model):
    _inherit = 'account.account'

    @api.model
    def _land_petty_cash_accounts(self):
        data = self.env['ir.model.data'].sudo().search([
            ('module', '=', MODULE), ('model', '=', 'account.account'), ('name', '=like', 'land_account_petty_cash_%')])
        return self.sudo().browse(data.mapped('res_id')).exists()


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _land_data(self, name):
        """以 ir.model.data 記住預設建過的記錄；回傳 (記錄, 是否建過)。建過但被刪掉的不再建。"""
        data = self.env['ir.model.data'].sudo().search([('module', '=', MODULE), ('name', '=', name)], limit=1)
        return (self.env[data.model].sudo().browse(data.res_id).exists() if data else None), bool(data)

    def _land_remember(self, name, record):
        self.env['ir.model.data'].sudo().create({
            'module': MODULE, 'name': name, 'model': record._name, 'res_id': record.id, 'noupdate': True})

    def _land_setup_accounting(self):
        """每家已有會計科目表的公司各建一次預設。"""
        for company in self.filtered('chart_template'):
            company = company.sudo().with_company(company)
            accounts = {key: company._land_account(key) for key in ACCOUNTS}
            company._land_petty_cash_journal()
            if accounts['cheque']:
                company._land_cheque_method(accounts['cheque'])
            if accounts['petty_cash']:
                company._land_petty_cash_product(accounts['petty_cash'])

    def _land_account(self, key):
        self.ensure_one()
        name = 'land_account_%s_%d' % (key, self.id)
        record, done = self._land_data(name)
        if done:
            return record
        code, account_type, reconcile, en, zh = ACCOUNTS[key]
        Account = self.env['account.account'].with_company(self)
        code = Account._search_new_account_code(code, cache=set())  # 原生：代號被用了就往後找
        account = Account.with_context(lang='en_US').create({
            'code': code, 'name': en, 'account_type': account_type, 'reconcile': reconcile,
            'company_ids': [(6, 0, [self.id])]})
        account.with_context(lang='zh_TW').name = zh
        self._land_remember(name, account)
        return account

    def _land_petty_cash_journal(self):
        self.ensure_one()
        name = 'land_journal_petty_cash_%d' % self.id
        record, done = self._land_data(name)
        if done:
            return record
        Journal = self.env['account.journal'].with_company(self)
        code = 'PTY'
        index = 1
        while Journal.search_count([('code', '=', code), ('company_id', '=', self.id)]):
            index += 1
            code = 'PTY%d' % index
        journal = Journal.with_context(lang='en_US').create({
            'name': 'Petty Cash', 'code': code, 'type': 'cash', 'company_id': self.id})
        journal.with_context(lang='zh_TW').name = '零用金'
        if journal.default_account_id:  # 建日記帳時原生一起建的現金科目，名稱也給中文
            journal.default_account_id.with_context(lang='zh_TW').name = '零用金'
        self._land_remember(name, journal)
        return journal

    def _land_cheque_method(self, account):
        """銀行日記帳加「支票」收款方式：收到先記支票待兌現，存入後再和銀行對帳。"""
        self.ensure_one()
        manual = self.env.ref('account.account_payment_method_manual_in')
        for journal in self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', self.id)]):
            name = 'land_cheque_method_%d' % journal.id
            _record, done = self._land_data(name)
            if done:
                continue
            line = self.env['account.payment.method.line'].create({
                'journal_id': journal.id, 'payment_method_id': manual.id, 'name': '支票',
                'payment_account_id': account.id})
            self._land_remember(name, line)

    def _land_petty_cash_product(self, account):
        """「預收零用金」：開發票給客戶，收入科目是代收款（負債），不算營收。"""
        self.ensure_one()
        name = 'land_product_petty_cash'
        product, done = self._land_data(name)
        if not done:
            product = self.env['product.template'].with_context(lang='en_US').create({
                'name': 'Petty Cash Prepayment', 'type': 'service', 'sale_ok': True, 'purchase_ok': False,
                'list_price': 0, 'invoice_policy': 'order', 'taxes_id': [(5, 0, 0)], 'supplier_taxes_id': [(5, 0, 0)],
                'description_sale': 'Prepaid by the client for registration fees, certificates, postage and similar costs.'})
            product.with_context(lang='zh_TW').write({
                'name': '預收零用金', 'description_sale': '當事人預付的規費、書狀費、謄本費、郵資等代墊款。'})
            self._land_remember(name, product)
        if product:
            company_product = product.with_company(self)
            if not company_product.property_account_income_id:
                company_product.property_account_income_id = account
