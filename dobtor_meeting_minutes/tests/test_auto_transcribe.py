# -*- coding: utf-8 -*-
"""上傳後自動轉錄、整場進度、完成提醒、說話者分段、不重複轉錄。"""
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

REC = 'odoo.addons.dobtor_meeting_minutes.models.note_recording'


@tagged('post_install', '-at_install')
class TestAutoTranscribe(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({'transcription_provider': 'remote',
                           'transcription_service_url': 'http://asr.example', 'transcription_auto': True})
        cls.note = cls.env['note.note'].create({'memo': '<p>m</p>', 'note_type': 'meeting'})
        cls.Rec = cls.env['note.recording']
        cls.Job = cls.env['note.transcribe.job']

    def _upload(self, start='2026-12-10T02:00:00.000Z', **extra):
        res = self.Rec._create_from_upload({
            'note_id': self.note.id, 'duration': 600, 'file_format': 'webm',
            'record_start': start, 'record_end': start, **extra}, b'audio')
        return self.Rec.browse(res['id'])

    # ----- 自動轉錄 -----
    def test_default_is_on(self):
        self.assertTrue(self.env['res.company'].create({'name': 'new co'}).transcription_auto)

    def test_upload_starts_transcription(self):
        rec = self._upload()
        self.assertEqual(rec.state, 'processing')
        self.assertEqual(self.Job.search([('recording_id', '=', rec.id)]).state, 'pending')
        self.assertEqual(self.note.transcript_state, 'processing')

    def test_company_can_turn_it_off(self):
        self.company.transcription_auto = False
        rec = self._upload()
        self.assertEqual(rec.state, 'uploaded')
        self.assertFalse(self.Job.search([('recording_id', '=', rec.id)]))

    def test_unconfigured_provider_does_not_start_or_fail(self):
        """預設服務商 assemblyai 沒填金鑰：上傳照常成功、不產生一堆錯誤"""
        self.company.transcription_provider = 'assemblyai'
        self.env['ir.config_parameter'].sudo().set_param('dobtor_meeting_minutes.transcription_api_key', '')
        self.assertEqual(self._upload().state, 'uploaded')

    def test_start_failure_never_breaks_the_upload(self):
        with mute_logger(REC), patch.object(type(self.Rec), 'action_transcribe', side_effect=ValueError('boom')):
            rec = self._upload()
        self.assertTrue(rec.exists())
        self.assertEqual(rec.state, 'uploaded')

    # ----- 整場狀態與進度 -----
    def test_not_complete_until_every_part_is_done(self):
        self.company.transcription_auto = False
        a, b = self._upload(), self._upload('2026-12-10T02:10:00.000Z')
        a.state = 'done'
        self.note._recompute_transcript_state()
        self.assertEqual(self.note.transcript_state, 'partial', '還有一段沒轉，不能叫完成')
        self.assertEqual((self.note.transcribed_count, self.note.untranscribed_count), (1, 1))
        b.state = 'done'
        self.note._recompute_transcript_state()
        self.assertEqual(self.note.transcript_state, 'done')

    def _notified(self):
        sent = []
        with patch.object(type(self.env['bus.bus']), '_sendone',
                          lambda self_, target, kind, message: sent.append((target, kind, message))):
            result = self.note._notify_transcription_complete()
        return result, sent

    def test_notify_only_when_the_whole_meeting_is_done(self):
        self.company.transcription_auto = False
        now = fields.Datetime.now()
        rec = self._upload((now - timedelta(minutes=10)).isoformat(), more='1')
        rec.write({'state': 'done', 'record_end': now})
        self.note._recompute_transcript_state()
        self.assertFalse(self._notified()[0], '還在錄音：這一段轉完不算整場完成')
        last = self._upload(now.isoformat())
        last.state = 'done'
        self.note._recompute_transcript_state()
        result, sent = self._notified()
        self.assertTrue(result)
        self.assertEqual(sent[0][0], self.note.user_id.partner_id)
        self.assertEqual(sent[0][1], 'simple_notification')
        self.assertTrue(sent[0][2]['sticky'])

    def test_abandoned_recording_is_not_waited_for_forever(self):
        self.company.transcription_auto = False
        rec = self._upload(more='1')
        rec.record_end = fields.Datetime.now() - timedelta(hours=1)
        self.assertFalse(self.note._is_recording_in_progress())

    # ----- 不重複轉錄 -----
    @contextmanager
    def _thread_env(self):
        """讓背景 worker 在測試交易裡執行（不真的 commit／開新連線）"""
        registry = MagicMock()
        registry.cursor.return_value.__enter__.return_value = self.env.cr
        registry.cursor.return_value.__exit__.return_value = False
        with patch('odoo.registry', return_value=registry), \
                patch.object(self.env.cr, 'commit'), patch.object(self.env.cr, 'rollback'), \
                patch.object(type(self.Job), '_start_heartbeat', classmethod(lambda c, d, i: (lambda: None))):
            yield

    def test_worker_skips_recordings_claimed_by_the_queue(self):
        a, b = self._upload(), self._upload('2026-12-10T02:10:00.000Z')
        self.Job.search([('recording_id', '=', a.id)]).state = 'running'   # 佇列排程已認領
        ran = []
        with self._thread_env(), patch.object(
                type(self.Rec), '_run_single_transcription',
                lambda rec, cr, env: (ran.append(rec.id), rec.write({'state': 'done'}))):
            self.Rec._async_transcribe_worker(self.env.cr.dbname, self.env.uid, (a | b).ids)
        self.assertEqual(ran, [b.id], '已被認領的那段不可再轉一次')

    def test_stopped_recording_is_not_transcribed(self):
        rec = self._upload()
        rec.action_cancel_processing()
        ran = []
        with self._thread_env(), patch.object(
                type(self.Rec), '_run_single_transcription', lambda r, cr, env: ran.append(r.id)):
            self.Rec._async_transcribe_worker(self.env.cr.dbname, self.env.uid, rec.ids)
        self.assertFalse(ran)

    def test_plain_user_job_is_marked_done(self):
        """一般使用者對工作佇列沒有寫入權：狀態寫不回去 → 被當成中斷、再轉一次"""
        user = new_test_user(self.env, login='at_user', groups='base.group_user')
        self.note.user_id = user
        rec = self._upload()
        with self._thread_env(), patch.object(
                type(self.Rec), '_run_single_transcription', lambda r, cr, env: r.write({'state': 'done'})):
            self.Rec.with_user(user)._async_transcribe_worker(self.env.cr.dbname, user.id, rec.ids)
        self.assertEqual(self.Job.search([('recording_id', '=', rec.id)]).state, 'done')

    # ----- 說話者分段 -----
    def _two_parts(self):
        self.company.transcription_auto = False
        a, b = self._upload(), self._upload('2026-12-10T02:10:00.000Z')
        for rec, text in ((a, '第一段發言'), (b, '第二段發言')):
            rec._save_segments([{'speaker': 'speaker_1', 'start': 0, 'end': 5, 'text': text}])
        return a, b

    def test_same_label_in_another_part_is_a_different_speaker(self):
        a, b = self._two_parts()
        maps = self.note.speaker_mapping_ids
        self.assertEqual(len(maps), 2)
        self.assertEqual(self.note.unmapped_speaker_count, 2)
        maps.filtered(lambda m: m.recording_id == a).display_name_override = '王小明'
        names = {s.recording_id: s.speaker_name for s in self.note.transcript_ids}
        self.assertEqual(names, {a: '王小明', b: 'speaker_1'}, '第二段的 speaker_1 不可套成王小明')
        self.assertEqual(self.note.unmapped_speaker_count, 1)
        self.assertEqual(maps.filtered(lambda m: m.recording_id == b).sample_text, '第二段發言')

    def test_old_whole_meeting_mapping_still_applies(self):
        a, b = self._two_parts()
        self.env['note.speaker.mapping'].create({
            'note_id': self.note.id, 'speaker_label': 'speaker_1', 'display_name_override': '舊資料'})
        self.assertEqual(set(self.note.transcript_ids.mapped('speaker_name')), {'舊資料'})

    def test_transcript_for_ai_marks_the_parts(self):
        self._two_parts()
        text = self.note._format_transcript_for_llm()
        self.assertIn('第 1 段錄音', text)
        self.assertIn('第 2 段錄音', text)

    def test_retranscribing_keeps_named_speakers(self):
        a, _b = self._two_parts()
        self.note.speaker_mapping_ids.filtered(lambda m: m.recording_id == a).display_name_override = '王小明'
        a._save_segments([{'speaker': 'speaker_1', 'start': 0, 'end': 5, 'text': '重轉'},
                          {'speaker': 'speaker_2', 'start': 5, 'end': 9, 'text': '另一位'}])
        mine = self.note.speaker_mapping_ids.filtered(lambda m: m.recording_id == a)
        self.assertEqual(sorted(mine.mapped('speaker_label')), ['speaker_1', 'speaker_2'])
        self.assertIn('王小明', self.note.transcript_ids.mapped('speaker_name'))

    # ----- 晚到的段落 -----
    def test_late_first_part_shifts_the_timeline(self):
        self.company.transcription_auto = False
        second = self._upload('2026-12-10T02:10:00.000Z')
        second._save_segments([{'speaker': 's', 'start': 5, 'end': 9, 'text': '第二段'}])
        self.assertEqual(self.note.transcript_ids.time_start, 5)
        self._upload('2026-12-10T02:00:00.000Z')   # 第一段上傳失敗，重試後才到
        self.assertEqual(self.note.transcript_ids.time_start, 605)

    def test_session_finished_with_every_part_already_done(self):
        """剛切完一段就按停止：最後一段是空的不會上傳，仍要發完成提醒"""
        self.company.transcription_auto = False
        rec = self._upload(fields.Datetime.now().isoformat(), more='1')
        rec.write({'state': 'done', 'record_end': fields.Datetime.now()})
        sent = []
        with patch.object(type(self.env['bus.bus']), '_sendone',
                          lambda self_, target, kind, message: sent.append(kind)):
            self.note.recording_session_finished()
            self.note.recording_session_finished()
        self.assertEqual(sent.count('simple_notification'), 1, '只提醒一次')
