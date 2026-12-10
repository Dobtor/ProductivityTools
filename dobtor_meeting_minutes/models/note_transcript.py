# -*- coding: utf-8 -*-

from odoo import api, fields, models


class NoteTranscriptSegment(models.Model):
    """逐字稿段落

    儲存語音辨識的每一段文字，包含：
    - 說話者標籤（SPEAKER_00, SPEAKER_01 等）
    - 時間戳記（開始/結束秒數）
    - 辨識文字內容
    - 信心度分數
    """
    _name = 'note.transcript.segment'
    _description = 'Transcript Segment'
    _order = 'time_start, id'

    note_id = fields.Many2one(
        'note.note',
        string='Meeting Minutes',
        required=True,
        ondelete='cascade',
        index=True,
    )
    recording_id = fields.Many2one(
        'note.recording',
        string='Recording',
        ondelete='cascade',
        index=True,
    )
    speaker_label = fields.Char(
        string='Speaker Label',
        help='Auto-detected speaker label (e.g. SPEAKER_00)',
    )
    speaker_name = fields.Char(
        string='Speaker Name',
        compute='_compute_speaker_name',
        store=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Contact',
        compute='_compute_speaker_name',
        store=True,
        help='Mapped contact from speaker mapping',
    )
    time_start = fields.Float(
        string='Start (seconds)',
    )
    time_end = fields.Float(
        string='End (seconds)',
    )
    text = fields.Text(
        string='Content',
        required=True,
    )
    confidence = fields.Float(
        string='Confidence',
        digits=(4, 3),
    )

    # ===== 計算方法 =====
    @api.depends('speaker_label', 'recording_id', 'note_id.speaker_mapping_ids.speaker_label',
                 'note_id.speaker_mapping_ids.recording_id',
                 'note_id.speaker_mapping_ids.partner_id',
                 'note_id.speaker_mapping_ids.display_name_override')
    def _compute_speaker_name(self):
        """從 speaker mapping 取得說話者名稱"""
        for seg in self:
            same_label = seg.note_id.speaker_mapping_ids.filtered(
                lambda m: m.speaker_label == seg.speaker_label and m._is_named())
            # 這一段自己的對應優先；沒填才用舊資料的「整場」對應
            mapping = (same_label.filtered(lambda m: m.recording_id and m.recording_id == seg.recording_id)
                       or same_label.filtered(lambda m: not m.recording_id))[:1]
            seg.partner_id = mapping.partner_id
            seg.speaker_name = mapping._get_name() or seg.speaker_label

    def _format_time(self, seconds):
        """將秒數格式化為 MM:SS"""
        total = int(seconds or 0)
        minutes, secs = divmod(total, 60)
        return f'{minutes:02d}:{secs:02d}'
