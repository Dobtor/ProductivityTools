# -*- coding: utf-8 -*-

import pytz

from odoo import api, fields, models

DEFAULT_TZ = 'Asia/Taipei'


class NoteTranscribeUsage(models.Model):
    """語音轉文字使用量明細 — 每次辨識一筆，長期保留。

    note.transcribe.log 是診斷用的：成功 30 天、失敗 180 天就清掉，錄音刪除時也跟著刪，
    不能拿來統計用量或對帳。這裡把當下的值存成快照，錄音、會議記錄刪除後仍保留。
    欄位順序與名稱對齊台灣大「使用量明細」，用清單的「匯出全部」就得到同格式的 Excel。
    """
    _name = 'note.transcribe.usage'
    _description = 'Transcription Usage'
    _order = 'used_at desc, id desc'
    _rec_name = 'title'

    user_email = fields.Char(string='Email', readonly=True)
    title = fields.Char(readonly=True)
    model_code = fields.Char(string='Model Code', readonly=True)
    result = fields.Selection(
        # 代碼沿用台灣大的任務狀態
        [('success', '3 (Succeeded)'), ('failed', '4 (Failed)')],
        string='Usage Status', required=True, readonly=True, index=True,
    )
    audio_duration = fields.Integer(string='Audio Length (seconds)', readonly=True)
    used_date = fields.Date(string='Usage Date', readonly=True, index=True)
    used_at = fields.Datetime(string='Usage Time', required=True, readonly=True, index=True)

    provider = fields.Selection(selection='_selection_transcription_provider', readonly=True)
    failure_reason = fields.Text(readonly=True)
    user_id = fields.Many2one('res.users', string='User', ondelete='set null', readonly=True, index=True)
    company_id = fields.Many2one('res.company', ondelete='set null', readonly=True)
    note_id = fields.Many2one('note.note', string='Meeting Minutes', ondelete='set null', readonly=True, index=True)
    recording_id = fields.Many2one('note.recording', string='Recording', ondelete='set null', readonly=True, index=True)

    @api.model
    def _selection_transcription_provider(self):
        return self.env['res.company']._fields['transcription_provider']._description_selection(self.env)

    @api.model
    def _create_from_logs(self, logs):
        """由執行紀錄產生用量明細（sudo：轉錄以一般使用者身分執行，對本模型沒有寫入權）。"""
        vals_list = []
        for log in logs.sudo():
            recording = log.recording_id
            user = recording.note_id.user_id or recording.create_uid
            used_at = log.started_at or log.create_date
            tz = pytz.timezone(user.tz or DEFAULT_TZ)
            vals_list.append({
                'user_email': user.email or user.login,
                'title': recording.name,
                'model_code': recording._get_transcription_model_code(log.provider),
                'result': 'success' if log.state == 'success' else 'failed',
                'audio_duration': round(log.audio_duration or 0),
                'used_at': used_at,
                'used_date': pytz.utc.localize(used_at).astimezone(tz).date(),
                'provider': log.provider,
                'failure_reason': log.error_message,
                'user_id': user.id,
                'company_id': recording._get_transcription_company().id,
                'note_id': recording.note_id.id,
                'recording_id': recording.id,
            })
        return self.sudo().create(vals_list)
