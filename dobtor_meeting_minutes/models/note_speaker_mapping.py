# -*- coding: utf-8 -*-

from odoo import api, fields, models


class NoteSpeakerMapping(models.Model):
    """說話者身分對應

    將語音辨識產生的匿名標籤（SPEAKER_00）
    對應到實際的會議出席者或手動輸入的姓名。

    ★ 標籤由服務商「逐段錄音各自」給：第 1 段的 speaker_1 與第 2 段的 speaker_1 不一定是
      同一個人，所以對應也分段（recording_id）。recording_id 空白＝舊資料，套用到整場。
    """
    _name = 'note.speaker.mapping'
    _description = 'Speaker Mapping'
    _order = 'note_id, recording_id, speaker_label'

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
        help='Speaker labels are assigned per recording part, so the same label in another '
             'part may be a different person.',
    )
    speaker_label = fields.Char(
        string='Speaker Label',
        required=True,
        help='Auto-detected label (e.g. SPEAKER_00)',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Contact',
        help='Map to a meeting attendee',
    )
    display_name_override = fields.Char(
        string='Display Name',
        help='Manual name override (used when not mapped to a contact)',
    )
    sample_text = fields.Char(
        string='Sample', compute='_compute_sample',
        help='Longest sentence of this speaker in this part, to recognise who it is.')
    segment_count = fields.Integer(string='Sentences', compute='_compute_sample')

    _sql_constraints = [
        ('unique_note_speaker', 'UNIQUE(note_id, recording_id, speaker_label)',
         'Each speaker label must be unique per recording part.'),
    ]

    def _is_named(self):
        self.ensure_one()
        return bool(self.partner_id or self.display_name_override)

    def _get_name(self):
        return self[:1].display_name_override or self[:1].partner_id.name or False

    @api.depends('speaker_label', 'recording_id', 'note_id.transcript_ids.text')
    def _compute_sample(self):
        texts = {}
        for seg in self.env['note.transcript.segment'].search([('note_id', 'in', self.note_id.ids)]):
            for key in ((seg.note_id.id, seg.recording_id.id, seg.speaker_label),
                        (seg.note_id.id, False, seg.speaker_label)):
                texts.setdefault(key, []).append(seg.text or '')
        for rec in self:
            mine = texts.get((rec.note_id.id, rec.recording_id.id or False, rec.speaker_label), [])
            rec.segment_count = len(mine)
            rec.sample_text = max(mine, key=len)[:60] if mine else False
