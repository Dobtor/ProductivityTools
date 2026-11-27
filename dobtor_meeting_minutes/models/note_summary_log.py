# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from ..utils.constants import SUMMARY_LOG_STATE_SELECTION, SUMMARY_RETRIABLE_CODES


class NoteSummaryLog(models.Model):
    """會議摘要執行紀錄 — 與 note.transcribe.log 對稱

    每次產生摘要寫一筆：
    - provider：送出當下的摘要服務商（★ 輪詢只看這裡，不看公司目前設定）
    - state=pending + external_ref：非同步服務商（例：AI Hub）送出後等待結果，
      由 cron `_cron_poll_pending_summaries` 接手查詢
    - 錯誤分類、延遲、長度統計
    """
    _name = 'note.summary.log'
    _description = 'Summary Generation Log'
    _order = 'create_date desc, id desc'
    _rec_name = 'display_name'

    display_name = fields.Char(compute='_compute_display_name', store=True)

    note_id = fields.Many2one(
        'note.note',
        string='Meeting',
        required=True,
        ondelete='cascade',
        index=True,
    )
    provider = fields.Selection(
        selection='_selection_summary_provider',
        string='Provider',
    )
    external_ref = fields.Char(
        string='External Reference',
        help='Job / run identifier at the provider, used to poll asynchronous results.',
    )
    template_id = fields.Many2one(
        'note.summary.template',
        string='Prompt Template',
    )

    attempt_no = fields.Integer(
        string='Attempt #',
        default=1,
        required=True,
    )

    state = fields.Selection(
        SUMMARY_LOG_STATE_SELECTION,
        string='Result', required=True, index=True, default='internal_error',
    )

    error_message = fields.Text()
    traceback = fields.Text()

    prompt_length = fields.Integer(
        string='Prompt Chars',
        help='Length of the prompt (instructions) sent to the provider.',
    )
    transcript_length = fields.Integer(
        string='Transcript Chars',
        help='Length of the transcript text sent to the provider.',
    )
    response_length = fields.Integer(
        string='Response Chars',
    )
    request_latency_ms = fields.Integer(string='Latency (ms)')

    started_at = fields.Datetime()
    ended_at = fields.Datetime()

    retriable = fields.Boolean(
        compute='_compute_retriable',
        store=True,
    )

    @api.model
    def _selection_summary_provider(self):
        # ★ 選項跟著公司設定欄位走：外掛服務商只要 selection_add 那一處
        return self.env['res.company']._fields['summary_provider']._description_selection(self.env)

    @api.depends('state')
    def _compute_retriable(self):
        for log in self:
            log.retriable = log.state in SUMMARY_RETRIABLE_CODES

    @api.depends('note_id', 'attempt_no', 'state')
    def _compute_display_name(self):
        state_dict = dict(self._fields['state'].selection)
        for log in self:
            note_name = (log.note_id.name or f'#{log.note_id.id}') if log.note_id else '?'
            log.display_name = _(
                '%(note)s / attempt %(n)s / %(state)s',
                note=note_name, n=log.attempt_no,
                state=state_dict.get(log.state, log.state),
            )

    def action_retry(self):
        """從 log 觸發該 note 的摘要重新產生"""
        self.ensure_one()
        if not self.retriable:
            raise UserError(_('This failure is not retriable.'))
        return self.note_id.action_generate_summary()

    def action_open_note(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'note.note',
            'res_id': self.note_id.id,
            'view_mode': 'form',
            'target': 'current',
        }
