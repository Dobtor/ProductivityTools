# -*- coding: utf-8 -*-
"""待辦精靈 × 筆記（自 dobtor_mail_activity 搬入）。"""

from odoo import Command, api, fields, models


def _title_from_first_note(record):
    """加入第一筆參考資料時，標題還是空的（或仍是安排動作的預設標題）→ 帶入那份筆記的標題（使用者 12/08）。
    已經打好的標題不改。"""
    if not record.note_ids:
        return
    summary = (record.summary or '').strip()
    default = (record.activity_type_id.summary or '').strip()
    if not summary or (default and summary == default):
        record.summary = record.note_ids[:1].name


class MailActivityActionWizardMixin(models.AbstractModel):
    """完成／取消／延期／轉移／改派精靈共用：顯示待辦的來源筆記。"""
    _inherit = 'mail.activity.action.wizard.mixin'

    note_id = fields.Many2one(
        'note.note',
        string='Related Note',
        related='activity_id.note_id',
        readonly=True,
    )


class MailActivityCreateWizard(models.TransientModel):
    _inherit = 'mail.activity.create.wizard'

    # ===== 獨立關聯筆記 =====
    note_id = fields.Many2one(
        'note.note',
        string='Related Note',
        help='Note whose to-do list will show this activity '
             '(independent of the target document).',
    )
    # 會議記錄（可多份）：預設帶入來源筆記；建立後成為待辦的 note_ids
    note_ids = fields.Many2many(
        'note.note', 'mail_activity_create_wizard_note_rel', 'wizard_id', 'note_id',
        string='Meeting Minutes',
        help='Meeting minutes (notes) this to-do belongs to; several can be chosen.',
    )

    @api.model
    def default_get(self, fields_list):
        """note_id 預設（來源參考）：僅在 context 明確帶入、或編輯 note.note 時帶入"""
        res = super().default_get(fields_list)
        if 'note_id' in fields_list and not res.get('note_id'):
            ctx = self.env.context
            note_id = ctx.get('default_note_id')
            if note_id:
                res['note_id'] = note_id
            elif ctx.get('active_model') == 'note.note' and ctx.get('active_id'):
                res['note_id'] = ctx['active_id']
        if 'note_ids' in fields_list and res.get('note_id') and not res.get('note_ids'):
            res['note_ids'] = [(6, 0, [res['note_id']])]
        return res

    @api.onchange('note_ids')
    def _onchange_note_ids_title(self):
        _title_from_first_note(self)

    def _prepare_extra_activity_values(self):
        vals = super()._prepare_extra_activity_values()
        # 一律明寫（清空時為 False），避免 context 的 default_note_id 又被 ORM 套回去。
        # 來源參考＝原本的來源筆記（仍在會議記錄裡）否則第一份；會議記錄全部帶入
        notes = self.note_ids
        source = self.note_id if self.note_id in notes else notes[:1]
        vals['note_id'] = source.id or False
        vals['note_ids'] = [(6, 0, notes.ids)]
        return vals


class MailActivityMergeWizard(models.TransientModel):
    _inherit = 'mail.activity.merge.wizard'

    merged_note_count = fields.Integer(
        string='Notes to Attach',
        compute='_compute_merged_note_count',
    )

    @api.depends('activity_ids', 'master_id')
    def _compute_merged_note_count(self):
        for wizard in self:
            sources = wizard.activity_ids - wizard.master_id
            notes = sources.mapped('note_ids') | sources.mapped('note_id')
            wizard.merged_note_count = len(notes - wizard.master_id.note_ids)


class MailActivityReassignWizard(models.TransientModel):
    _inherit = 'mail.activity.reassign.wizard'

    def _prepare_new_activity_values(self, reassign_note):
        """改派產生的新待辦保留筆記關聯：來源參考（note_id）與全部參考資料（note_ids）。

        以 sudo 讀取：改派人看不到的筆記（可見範圍）也要帶過去，不可因改派而遺失。
        """
        vals = super()._prepare_new_activity_values(reassign_note)
        activity = self.activity_id.sudo().with_context(active_test=False)
        if activity.note_id:
            vals['note_id'] = activity.note_id.id
        if activity.note_ids:
            vals['note_ids'] = [Command.set(activity.note_ids.ids)]
        return vals


class MailActivityTransferWizard(models.TransientModel):
    _inherit = 'mail.activity.transfer.wizard'

    def _prepare_transfer_values(self):
        """來源是 note.note 時，保留 note_id 關聯"""
        vals = super()._prepare_transfer_values()
        if self.source_model == 'note.note':
            vals['note_id'] = self.source_id
        return vals
