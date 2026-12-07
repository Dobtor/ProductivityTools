# -*- coding: utf-8 -*-
import base64
from datetime import datetime
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import HttpCase, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMeetingNotesSummary(TransactionCase):
    """邊錄邊記：手記＋逐字稿合併摘要；記錄者想法只在內部。"""

    NOTES = ('<p>[16:05] 客戶希望下單後即時同步 ERP</p>'
             '<p class="o_mm_point">[16:12] 📌 重點：黑貓物流編號要回寫</p>'
             '<p class="o_mm_thought">[16:20] 💡 想法：刷卡機串接可能要另外報價</p>')

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = 'Asia/Taipei'
        cls.note = cls.env['note.note'].create({'note_type': 'meeting', 'memo': cls.NOTES})

    def _capture(self, note, summary='<h2>會議重點</h2><p>a</p><h2>記錄者觀點與後續想法</h2><p>內部</p><h2>待釐清事項</h2><p>無</p>'):
        captured = {}

        def fake(self_, provider, instructions, transcript):
            captured.update(instructions=instructions, transcript=transcript)
            return 'done', summary

        with patch.object(type(note), '_summary_dispatch_submit', fake):
            note._run_summary('fake')
        return captured

    def _add_transcript(self):
        att = self.env['ir.attachment'].create({
            'name': 'a.webm', 'type': 'binary', 'datas': base64.b64encode(b'x'),
            'res_model': 'note.note', 'res_id': self.note.id})
        rec = self.env['note.recording'].create({
            'note_id': self.note.id, 'attachment_id': att.id, 'file_format': 'webm',
            'record_start': datetime(2026, 12, 4, 8, 1, 0)})
        rec._save_segments([{'speaker': 'speaker_1', 'start': 660, 'end': 670, 'text': '物流編號會回傳'}])

    def test_notes_and_transcript_both_given_to_ai_with_clock_times(self):
        self._add_transcript()
        captured = self._capture(self.note)
        self.assertIn('## 記錄者手記', captured['instructions'])
        self.assertIn('黑貓物流編號要回寫', captured['instructions'])
        self.assertIn('💡 想法：刷卡機串接', captured['instructions'])
        self.assertIn('記錄者觀點與後續想法', captured['instructions'])
        # 錄音 08:01 UTC＝16:01 台北，第 660 秒 → 16:12:00，對得上手記 [16:12]
        self.assertIn('[16:12:00] speaker_1：物流編號會回傳', captured['transcript'])

    def test_notes_only_meeting_can_be_summarized(self):
        captured = self._capture(self.note)
        self.assertIn('沒有錄音逐字稿', captured['transcript'])
        self.assertEqual(self.note.summary_state, 'done')
        # 有手記就能產生摘要：不再回「沒有逐字稿」的警告（本機沒設服務商，會停在「請選服務商」）
        try:
            res = self.note.action_generate_summary()
        except UserError as e:
            self.assertIn('Summary Provider', str(e))
        else:
            self.assertNotEqual(res.get('params', {}).get('type'), 'warning')

    def test_empty_template_notes_do_not_count(self):
        note = self.env['note.note'].with_context(default_note_type='meeting').create({'note_type': 'meeting'})
        self.assertIn('議程', note.memo, '套了標準範本')
        self.assertEqual(note._memo_notes_for_llm(), '')
        res = note.action_generate_summary()
        self.assertEqual(res['params']['type'], 'warning')

    def test_recorder_thoughts_section_is_internal(self):
        self._capture(self.note)
        self.assertIn('class="o_mm_internal"', self.note.meeting_summary)
        self.assertNotIn('待釐清', self.note.meeting_summary.split('o_mm_internal')[1].split('</div>')[0],
                         '只包住記錄者觀點那一節')

    def test_apply_replaces_page_and_saves_original_record(self):
        title = self.note.name
        self._capture(self.note)
        self.note.action_apply_summary_to_memo()
        self.assertNotIn('黑貓物流編號要回寫', str(self.note.memo), '整頁換成摘要')
        self.assertIn('會議重點', str(self.note.memo))
        self.assertIn('黑貓物流編號要回寫', str(self.note.memo_original), '原本內容存進原始記錄')
        self.assertEqual(self.note.name, title, '標題不會變成摘要的第一行')
        # 重新套用：只換內容，原始記錄不被摘要蓋掉；之後再摘要仍以原始記錄當手記
        self._capture(self.note, summary='<h2>會議重點</h2><p>第二版</p>')
        self.note.action_apply_summary_to_memo()
        self.assertIn('第二版', str(self.note.memo))
        self.assertIn('黑貓物流編號要回寫', str(self.note.memo_original))
        self.assertNotIn('第二版', str(self.note.memo_original))
        self.assertIn('黑貓物流編號要回寫', self.note._memo_notes_for_llm())
        # 還原
        self.note.action_restore_memo_original()
        self.assertIn('黑貓物流編號要回寫', str(self.note.memo))
        self.assertFalse(self.note.memo_original)

    def test_client_view_hides_internal_parts(self):
        self._capture(self.note)
        self.note.action_apply_summary_to_memo()
        external = str(self.note.memo_external)
        self.assertIn('會議重點', external)
        self.assertNotIn('記錄者觀點', external, '摘要的記錄者觀點一節不給客戶看')
        self.note.action_restore_memo_original()
        external = str(self.note.memo_external)
        self.assertIn('黑貓物流編號要回寫', external)
        self.assertNotIn('刷卡機串接可能要另外報價', external, '💡 想法不給客戶看')


@tagged('post_install', '-at_install')
class TestMeetingNotesTour(HttpCase):

    def test_tour_record_and_take_notes(self):
        note = self.env['note.note'].create({'note_type': 'meeting', 'memo': '<p>開場</p>'})
        self.start_tour(f'/odoo/action-dobtor_meeting_minutes.action_meeting_minutes/{note.id}',
                        'dobtor_meeting_notes_tour', login='admin', timeout=120)
        self.assertIn('o_mm_thought', str(note.memo), '想法段落存檔成功')
        self.assertRegex(str(note.memo), r'\[\d{2}:\d{2}\]')
        self.assertTrue(note.recording_ids)
