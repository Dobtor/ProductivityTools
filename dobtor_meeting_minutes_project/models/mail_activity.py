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
        activities = super().create(vals_list)
        activities._link_notes_to_task()
        return activities

    def write(self, vals):
        res = super().write(vals)
        if 'note_ids' in vals or 'note_id' in vals or 'res_id' in vals or 'res_model' in vals:
            self._link_notes_to_task()
        return res

    def _link_notes_to_task(self):
        """掛在任務上的待辦所引用的筆記，自動加進任務的參考資料（只加不刪：解除待辦的筆記不動任務）。

        以系統身分寫入：建待辦的人不一定能改任務，但「這份筆記和任務有關」是事實；
        看不看得到那份筆記仍由筆記的可見範圍決定（任務上只顯示「另有 N 份看不到」）。"""
        Task = self.env['project.task'].sudo()
        for activity in self.sudo().filtered(lambda a: a.res_model == 'project.task' and a.res_id):
            notes = activity.with_context(active_test=False).note_ids
            if not notes:
                continue
            task = Task.browse(activity.res_id).exists()
            missing = notes - task.with_context(active_test=False).note_ids
            if task and missing:
                task.write({'note_ids': [(4, n.id) for n in missing]})

    def _fallback_partner_id(self):
        return super()._fallback_partner_id() or (
            self.note_id.sudo().customer_partner_ids[:1].id
            if self.note_id.note_type == 'meeting' else False)
