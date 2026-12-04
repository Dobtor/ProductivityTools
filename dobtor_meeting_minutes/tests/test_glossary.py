# -*- coding: utf-8 -*-
import base64
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import Command
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestGlossary(TransactionCase):
    """名詞對照：更正逐字稿（可還原）、辨識完成自動套用、帶進 AI 摘要"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Term = cls.env['note.glossary.term']
        cls.Term.create({'term': '晶璽', 'variants': '金喜, 金璽', 'description': '客戶公司'})
        cls.Term.create({'term': '糧品', 'variants': '涼平、良品'})
        client = cls.env['res.partner'].create({'name': '黑貓宅急便', 'is_company': True})
        contact = cls.env['res.partner'].create({'name': '王小明', 'parent_id': client.id})
        start = datetime(2026, 12, 4, 8, 0)
        event = cls.env['calendar.event'].create({
            'name': 'CRM 串接討論', 'start': start, 'stop': start + timedelta(hours=1),
            'partner_ids': [Command.set(contact.ids)]})
        cls.note = cls.env['note.note'].create({
            'memo': '<p>m</p>', 'note_type': 'meeting',
            'calendar_event_ids': [Command.link(event.id)]})
        att = cls.env['ir.attachment'].create({
            'name': 'a.webm', 'type': 'binary', 'datas': base64.b64encode(b'x'),
            'res_model': 'note.note', 'res_id': cls.note.id})
        cls.recording = cls.env['note.recording'].create({
            'note_id': cls.note.id, 'attachment_id': att.id, 'file_format': 'webm'})

    def _segments(self):
        return self.note.transcript_ids.sorted('time_start').mapped('text')

    def test_transcription_applies_glossary_and_keeps_original(self):
        self.recording._save_segments([
            {'speaker': 'speaker_1', 'start': 0, 'end': 5, 'text': '金喜這邊下單之後'},
            {'speaker': 'speaker_2', 'start': 5, 'end': 9, 'text': '再打回涼平，良品也一樣'},
            {'speaker': 'speaker_2', 'start': 9, 'end': 12, 'text': '沒有要改的句子'},
        ])
        self.assertEqual(self._segments(), ['晶璽這邊下單之後', '再打回糧品，糧品也一樣', '沒有要改的句子'])
        first = self.note.transcript_ids.sorted('time_start')[0]
        self.assertEqual(first.original_text, '金喜這邊下單之後')
        self.note.action_restore_transcript_original()
        self.assertEqual(self._segments()[0], '金喜這邊下單之後')
        self.assertFalse(first.original_text)

    def test_meeting_terms_and_manual_apply(self):
        self.recording._save_segments([{'speaker': 'speaker_1', 'start': 0, 'end': 5, 'text': '用卡雞刷卡'}])
        self.note.write({'glossary_term_ids': [Command.create({'term': '卡機', 'variants': '卡雞'})]})
        self.note.action_apply_glossary()
        self.assertEqual(self._segments(), ['用卡機刷卡'])
        other = self.env['note.note'].create({'memo': '<p>x</p>', 'note_type': 'meeting'})
        self.assertNotIn('卡機', [g['term'] for g in other._get_glossary()], '會議專用名詞不影響其他會議')

    def test_longer_variant_wins(self):
        self.Term.create({'term': '晶璽科技', 'variants': '金喜科技'})
        self.recording._save_segments([{'speaker': 's', 'start': 0, 'end': 1, 'text': '金喜科技和金喜'}])
        self.assertEqual(self._segments(), ['晶璽科技和晶璽'])

    def test_summary_prompt_contains_glossary_and_attendees(self):
        self.recording._save_segments([{'speaker': 's', 'start': 0, 'end': 1, 'text': '金喜'}])
        captured = {}

        def fake_submit(provider, instructions, transcript):
            captured['instructions'] = instructions
            return 'done', '<p>ok</p>'

        with patch.object(type(self.note), '_summary_dispatch_submit',
                          lambda self_, p, i, t: fake_submit(p, i, t)):
            self.note._run_summary('fake')
        text = captured['instructions']
        self.assertIn('## 專有名詞對照', text)
        self.assertIn('晶璽（客戶公司）：可能被寫成 金喜、金璽', text)
        self.assertIn('王小明', text, '與會者自動帶入')
        self.assertIn('黑貓宅急便', text, '客戶公司自動帶入')
        self.assertIn('CRM 串接討論', text, '會議標題自動帶入')

    def test_term_cannot_be_its_own_variant(self):
        with self.assertRaises(Exception):
            self.Term.create({'term': '晶璽', 'variants': '晶璽'})
