# -*- coding: utf-8 -*-
from odoo import api, models


class MailActivityCreateWizard(models.TransientModel):
    """會議記錄有商機時：「/建立待辦」的目標文件預填商機，客戶帶商機客戶。"""
    _inherit = 'mail.activity.create.wizard'

    @api.model
    def _meeting_prefill(self, note):
        vals = super()._meeting_prefill(note)
        lead = note.lead_id
        if lead:
            if lead.partner_id:
                vals['partner_id'] = lead.partner_id.id
            if self._target_allowed('crm.lead'):
                vals['target_ref'] = 'crm.lead,%s' % lead.id
        return vals
