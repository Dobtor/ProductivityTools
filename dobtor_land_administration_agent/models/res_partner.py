# -*- coding: utf-8 -*-
"""用電話找客戶：櫃檯習慣輸入 0912345678，系統存的是 +886 912 345 678。"""
import re

from odoo import api, models
from odoo.osv import expression

from .land_environment import is_land

PHONE = re.compile(r'^[+\d][\d\s().\-#]{3,}$')


class MailThreadPhone(models.AbstractModel):
    _inherit = 'mail.thread.phone'

    def _search_phone_mobile_search(self, operator, value):
        """開頭的 0 與國碼視為相同，兩種寫法都找。反向條件（不包含）維持原生。"""
        domain = super()._search_phone_mobile_search(operator, value)
        other = self._phone_other_form(value) if operator in ('ilike', 'like', '=') else False
        if not other:
            return domain
        return expression.OR([domain, super()._search_phone_mobile_search(operator, other)])

    @api.model
    def _phone_other_form(self, value):
        """0912… ↔ +886912…。國碼用公司的國家，沒有設定時不處理。"""
        code = self.env.company.country_id.phone_code
        digits = re.sub(r'[^\d+]', '', value) if isinstance(value, str) else ''
        if not code or len(digits) < 4:
            return False
        for prefix in ('+%s' % code, '00%s' % code):
            if digits.startswith(prefix):
                return '0' + digits[len(prefix):].lstrip('0')
        if digits.startswith('0') and not digits.startswith('00'):
            return '+%s%s' % (code, digits[1:])
        return False


class ResPartner(models.Model):
    _inherit = 'res.partner'

    @api.model
    def _search_display_name(self, operator, value):
        """選客戶的欄位也能直接輸入電話，否則找不到就會多建一位叫做這串號碼的聯絡人。"""
        domain = super()._search_display_name(operator, value)
        if operator in ('ilike', 'like', '=') and isinstance(value, str) and PHONE.match(value.strip()) \
                and is_land(self.env):
            domain = expression.OR([domain, [('phone_mobile_search', 'ilike', value.strip())]])
        return domain
