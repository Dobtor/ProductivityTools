# -*- coding: utf-8 -*-
from odoo import api, models


class MailActivity(models.Model):
    """從會議記錄建立的待辦：沒帶專案時用會議記錄的專案；客戶推不出來時用
    會議記錄的第一個客戶公司（優先序：所屬商機 > 專案客戶 > 會議記錄客戶）。
    涵蓋所有建立路徑（建立待辦視窗、程式建立如 AI 從筆記掃出的待辦）。"""
    _inherit = 'mail.activity'

    @api.model_create_multi
    def create(self, vals_list):
        default_note = self.env.context.get('default_note_id')
        Note = self.env['note.note'].sudo()
        for vals in vals_list:
            note_id = vals.get('note_id') or default_note
            if not note_id or vals.get('project_id'):
                continue
            note = Note.browse(note_id).exists()
            if note.note_type == 'meeting' and note.project_id:
                vals['project_id'] = note.project_id.id
        return super().create(vals_list)

    def _fallback_partner_id(self):
        return super()._fallback_partner_id() or (
            self.note_id.sudo().customer_partner_ids[:1].id
            if self.note_id.note_type == 'meeting' else False)
