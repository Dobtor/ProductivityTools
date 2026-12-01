# -*- coding: utf-8 -*-
from odoo import api, models


class MailActivity(models.Model):
    """從會議記錄建立的待辦：歸到會議記錄的商機（關聯文件是會議記錄本身時也是），
    完成時登錄的工時就算在該商機的售前成本。"""
    _inherit = 'mail.activity'

    @api.model_create_multi
    def create(self, vals_list):
        default_note = self.env.context.get('default_note_id')
        Note = self.env['note.note'].sudo()
        for vals in vals_list:
            note_id = vals.get('note_id') or default_note
            if not note_id or vals.get('lead_id') or vals.get('res_model') == 'crm.lead':
                continue
            note = Note.browse(note_id).exists()
            if note.note_type == 'meeting' and note.lead_id:
                vals['lead_id'] = note.lead_id.id
        return super().create(vals_list)
