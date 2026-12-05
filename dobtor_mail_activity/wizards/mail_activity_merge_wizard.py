# -*- coding: utf-8 -*-

from odoo import api, fields, models, Command, _
from odoo.exceptions import UserError


class MailActivityMergeWizard(models.TransientModel):
    """合併待辦精靈

    功能說明:
    - 從清單多選數筆待辦，指定其中一筆為「主待辦」
    - 其餘待辦封存並留下 merged_into_id 指標（不刪除，可解除合併）
    - 指向被併入者的膠囊由讀取時轉向（筆記引用與膠囊改寫見 dobtor_meeting_minutes）

    合併規則（已定案）：
      預估工時 → 取主待辦；截止日/緊急/重要 → 取最嚴重；
      筆記引用 → 聯集；待辦註記與完成回饋 → 附加不覆蓋；
      工時表記錄 → 搬到主待辦（actual_hours 是 stored compute 會自動重算）。
    """
    _name = 'mail.activity.merge.wizard'
    _description = 'Merge Activities Wizard'

    activity_ids = fields.Many2many(
        'mail.activity',
        string='Activities to Merge',
        required=True,
        help='All selected activities, including the master.',
    )
    master_id = fields.Many2one(
        'mail.activity',
        string='Master Activity',
        required=True,
        domain="[('id', 'in', activity_ids)]",
        help='The activity that survives; everything else is merged into it.',
    )
    activity_count = fields.Integer(
        string='Activity Count',
        compute='_compute_merge_preview',
    )
    # 警示：跨負責人 / 跨關聯文件
    other_assignee_warning = fields.Char(compute='_compute_merge_preview')
    other_document_warning = fields.Char(compute='_compute_merge_preview')

    @api.model
    def default_get(self, fields_list):
        """批次入口（清單多選）傳 default_activity_ids 或 active_ids。

        主待辦預設挑「截止日最早、其次 id 最小」的那一筆 —— 合併多半是把零碎
        的重複待辦收攏到最早要交的那一張，但使用者仍可自行改選。
        """
        res = super().default_get(fields_list)

        ids = list(self.env.context.get('default_activity_ids') or [])
        if not ids and self.env.context.get('active_model') == 'mail.activity':
            ids = list(self.env.context.get('active_ids') or [])
        if not ids:
            return res

        activities = self.env['mail.activity'].browse(ids).exists()
        res['activity_ids'] = [Command.set(activities.ids)]
        if not res.get('master_id'):
            candidates = activities.filtered('active') or activities
            master = min(
                candidates,
                key=lambda a: (a.date_deadline or fields.Date.today(), a.id),
                default=False,
            )
            if master:
                res['master_id'] = master.id
        return res

    @api.depends('activity_ids', 'master_id')
    def _compute_merge_preview(self):
        for wizard in self:
            sources = wizard.activity_ids - wizard.master_id
            wizard.activity_count = len(wizard.activity_ids)

            others = sources.filtered(
                lambda a: a.user_id and a.user_id != wizard.master_id.user_id)
            wizard.other_assignee_warning = ', '.join(
                sorted(set(others.mapped('user_id.name')))) if others else False

            docs = sources.filtered(
                lambda a: (a.res_model, a.res_id) != (
                    wizard.master_id.res_model, wizard.master_id.res_id)
                and a.res_model)
            wizard.other_document_warning = ', '.join(
                sorted(set(d.res_document_display for d in docs if d.res_document_display))
            ) if docs else False

    @api.onchange('activity_ids')
    def _onchange_activity_ids(self):
        """選取範圍縮小後，主待辦若已不在其中則清空，避免送出時才報錯。"""
        if self.master_id and self.master_id not in self.activity_ids:
            self.master_id = False

    def action_merge(self):
        self.ensure_one()
        if len(self.activity_ids) < 2:
            raise UserError(_('Select at least two activities to merge.'))
        if self.master_id not in self.activity_ids:
            raise UserError(_('The master activity must be one of the selected activities.'))

        self.activity_ids.action_merge(self.master_id)

        # 回到主待辦，讓使用者確認合併結果
        return {
            'type': 'ir.actions.act_window',
            'name': _('Merged Activity'),
            'res_model': 'mail.activity',
            'res_id': self.master_id.id,
            'view_mode': 'form',
            'views': [(self.env.ref(
                'dobtor_mail_activity.mail_activity_view_form_schedule').id, 'form')],
            'target': 'current',
        }


class MailActivityMergeIntoWizard(models.TransientModel):
    """併入：從單筆待辦把它併進另一筆進行中的待辦（表單上的「併入」）。

    與清單多選的「合併待辦」走同一套 action_merge 規則：本筆封存並指向目標，可解除合併。
    預設只列同一張單據上的待辦，可關掉改搜尋全部。
    """
    _name = 'mail.activity.merge.into.wizard'
    _description = 'Merge Into'

    activity_id = fields.Many2one('mail.activity', string='Activity', required=True, readonly=True)
    source_res_model = fields.Char(related='activity_id.res_model')
    # 用一般整數（非 Many2oneReference）：網頁端的 many2one_reference 值是物件，放進 domain 會送出 dict
    # → 伺服器 int() 失敗（admin 12/05 併入下拉搜尋報錯）
    source_res_id = fields.Integer(compute='_compute_source_res_id')
    same_document = fields.Boolean(string='Same Document Only', default=True)
    target_id = fields.Many2one(
        'mail.activity', string='Merge Into', required=True,
        domain="[('active', '=', True), ('merged_into_id', '=', False), ('id', '!=', activity_id)]"
               " + ([('res_model', '=', source_res_model), ('res_id', '=', source_res_id)]"
               " if same_document and source_res_model else [])")
    other_assignee_warning = fields.Char(compute='_compute_warnings')

    @api.depends('activity_id')
    def _compute_source_res_id(self):
        for wiz in self:
            wiz.source_res_id = wiz.activity_id.res_id or 0

    @api.depends('activity_id', 'target_id')
    def _compute_warnings(self):
        for wiz in self:
            src = wiz.activity_id
            wiz.other_assignee_warning = (
                src.user_id.name if src.user_id and wiz.target_id and src.user_id != wiz.target_id.user_id
                else False)

    def _validate(self):
        self.ensure_one()
        if not self.target_id.active or self.target_id.merged_into_id:
            raise UserError(_('Choose an in-progress activity to merge into.'))

    def action_merge(self):
        self.ensure_one()
        self._validate()
        target = self.target_id
        self.activity_id.action_merge(target)
        return {
            'type': 'ir.actions.act_window',
            'name': _('Merged Activity'),
            'res_model': 'mail.activity',
            'res_id': target.id,
            'view_mode': 'form',
            'views': [(self.env.ref('dobtor_mail_activity.mail_activity_view_form_schedule').id, 'form')],
            'target': 'current',
        }
