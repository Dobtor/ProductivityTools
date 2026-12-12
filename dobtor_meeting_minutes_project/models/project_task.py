# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class ProjectTask(models.Model):
    """任務的「參考資料」：和提報同一個元件（note_links），可加入、解除會議記錄或筆記，點開就看。

    在筆記裡「/建立待辦」掛到任務上時，那份筆記自動加進任務的參考資料（見 mail_activity.py）。
    關聯表另開 project_task_note_rel，不和待辦的 mail_activity_note_rel 共用。
    """
    _inherit = 'project.task'

    note_ids = fields.Many2many(
        'note.note', 'project_task_note_rel', 'task_id', 'note_id',
        string='Reference Materials', copy=False,
        help='Meeting minutes and notes about this task. Notes that to-dos on this task '
             'were created from are added automatically.')
    note_count = fields.Integer(string='Referenced Note Count', compute='_compute_note_count')
    # 掛著但目前使用者沒有讀取權限的筆記份數（會議記錄有可見範圍，清單只列看得到的）
    note_hidden_count = fields.Integer(string='Hidden Reference Materials', compute='_compute_note_count')

    @api.depends('note_ids')
    def _compute_note_count(self):
        for task in self:
            task.note_count = len(task.note_ids)
            total = len(task.sudo().with_context(active_test=False).note_ids) if task.id else 0
            task.note_hidden_count = max(total - task.note_count, 0)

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
