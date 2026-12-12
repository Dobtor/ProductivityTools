# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProjectProject(models.Model):
    """專案的「參考資料」：和任務、提報同一個元件（note_links）。

    來源有兩種，合在同一份清單：
    - 自動：筆記的「專案」欄位指到這個專案（例如專案計畫、規格、這個專案的會議記錄）
    - 手動：在專案上「加入既有的參考資料」（manual_note_ids，另開 project_project_note_rel）
    解除時：手動加的直接拿掉；自動列出的等於把那份筆記的「專案」清空（沒有權限改那份筆記就擋下）。
    任務的參考資料不彙整上來，專案只放整個專案層級的文件。
    """
    _inherit = 'project.project'

    manual_note_ids = fields.Many2many(
        'note.note', 'project_project_note_rel', 'project_id', 'note_id',
        string='Linked Reference Materials', copy=False)
    note_ids = fields.Many2many(
        'note.note', string='Reference Materials',
        compute='_compute_note_ids', inverse='_inverse_note_ids',
        help='Notes whose project is this project, plus notes linked here by hand.')
    note_count = fields.Integer(string='Referenced Note Count', compute='_compute_note_ids')
    note_hidden_count = fields.Integer(string='Hidden Reference Materials', compute='_compute_note_ids')

    def _auto_notes(self, sudo=False):
        Note = self.env['note.note']
        if sudo:
            Note = Note.sudo().with_context(active_test=False)
        return Note.search([('project_id', '=', self.id)]) if self.id else Note

    @api.depends('manual_note_ids')
    def _compute_note_ids(self):
        for project in self:
            notes = project.manual_note_ids | project._auto_notes()
            project.note_ids = notes
            project.note_count = len(notes)
            if project.id:
                total = (project.sudo().with_context(active_test=False).manual_note_ids
                         | project._auto_notes(sudo=True))
                project.note_hidden_count = max(len(total) - len(notes), 0)
            else:
                project.note_hidden_count = 0

    def _inverse_note_ids(self):
        for project in self:
            auto = project._auto_notes()
            removed_auto = auto - project.note_ids
            if removed_auto:
                try:
                    removed_auto.check_access('write')
                except Exception:
                    raise UserError(_(
                        'These notes belong to this project through their own "Project" field; '
                        'only their owners can detach them: %s', ', '.join(removed_auto.mapped('display_name'))))
                removed_auto.write({'project_id': False})
            # 看不到的手動連結保留（使用者沒看到就不能解除）
            hidden = project.sudo().manual_note_ids - project.manual_note_ids
            project.manual_note_ids = (project.note_ids - auto) | hidden

    def action_view_notes(self):
        """統計按鈕「參考資料 N」。"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Reference Materials'),
            'res_model': 'note.note',
            'view_mode': 'list,kanban,form',
            'views': [(False, 'list'), (False, 'kanban'), (False, 'form')],
            'domain': [('id', 'in', self.note_ids.ids)],
            'context': {'create': False},
        }
