# -*- coding: utf-8 -*-
"""Industry template, opportunity part: CRM stages (added next to the existing ones, never renamed)."""
from odoo import api, models

# (名稱, 順序, 成交)
SOFTWARE_CRM_STAGES = [
    ('聯繫', 11, False),
    ('訪談', 12, False),
    ('提案', 13, False),
    ('審約', 14, False),
    ('簽約', 15, True),
]


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _dobtor_activity_template_load(self, code):
        parts = super()._dobtor_activity_template_load(code)
        if code == 'software':
            Stage = self.env['crm.stage'].sudo()
            for name, sequence, won in SOFTWARE_CRM_STAGES:
                if not Stage.search_count([('name', '=', name)]):
                    Stage.create({'name': name, 'sequence': sequence, 'is_won': won})
            parts.append('crm_stages')
        return parts
