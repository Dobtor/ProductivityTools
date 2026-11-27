# -*- coding: utf-8 -*-
"""可切換服務商：送出時記下服務商、每家各自金鑰、摘要的同步／非同步流程。"""

import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.dobtor_meeting_minutes.models.note_note_summary import SummaryError

FAKE_SELECTION = [('fake', 'Fake Provider')]


@tagged('post_install', '-at_install')
class TestTranscriptionProviderSnapshot(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.note = cls.env['note.note'].create({'name': 'Switch Meeting', 'note_type': 'meeting'})
        attachment = cls.env['ir.attachment'].create({
            'name': 'a.webm', 'type': 'binary',
            'datas': base64.b64encode(b'fake audio'),
            'res_model': 'note.note', 'res_id': cls.note.id,
        })
        cls.recording = cls.env['note.recording'].create({
            'note_id': cls.note.id, 'attachment_id': attachment.id,
            'duration': 10.0, 'file_format': 'webm', 'file_size': 10,
        })

    def test_provider_recorded_when_submitted(self):
        self.company.transcription_provider = 'remote'
        self.recording.action_transcribe()
        self.assertEqual(self.recording.transcription_provider, 'remote')

        # 公司中途改設定，已送出的錄音仍用送出時的服務商
        self.company.transcription_provider = 'api'
        self.assertEqual(self.recording._effective_transcription_provider(), 'remote')

        Recording = type(self.recording)
        with patch.object(Recording, '_transcribe_remote', return_value=[]) as remote, \
                patch.object(Recording, '_transcribe_api', return_value=[]) as api:
            self.recording._process_transcription()
        remote.assert_called_once()
        api.assert_not_called()

    def test_unsubmitted_recording_follows_company(self):
        self.company.transcription_provider = 'api'
        self.assertFalse(self.recording.transcription_provider)
        self.assertEqual(self.recording._effective_transcription_provider(), 'api')

    def test_each_provider_reads_its_own_key(self):
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('dobtor_meeting_minutes.transcription_api_key', 'aai-key')
        ICP.set_param('dobtor_meeting_minutes.openai_api_key', 'oai-key')
        self.assertEqual(self.recording._get_transcription_api_key('assemblyai'), 'aai-key')
        self.assertEqual(self.recording._get_transcription_api_key('api'), 'oai-key')
        self.assertEqual(self.recording._get_transcription_api_key('remote'), '')


@tagged('post_install', '-at_install')
class TestSummaryProviders(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.note = cls.env['note.note'].create({'name': 'Summary Meeting', 'note_type': 'meeting'})
        attachment = cls.env['ir.attachment'].create({
            'name': 'a.webm', 'type': 'binary',
            'datas': base64.b64encode(b'fake audio'),
            'res_model': 'note.note', 'res_id': cls.note.id,
        })
        recording = cls.env['note.recording'].create({
            'note_id': cls.note.id, 'attachment_id': attachment.id,
            'duration': 10.0, 'file_format': 'webm', 'file_size': 10,
        })
        cls.env['note.transcript.segment'].create({
            'note_id': cls.note.id, 'recording_id': recording.id,
            'speaker_label': 'A', 'time_start': 0, 'time_end': 5,
            'text': '下週一前完成報價',
        })
        cls.Note = type(cls.note)
        cls.Log = type(cls.env['note.summary.log'])

    def setUp(self):
        super().setUp()
        # 測試用的假服務商：讓紀錄的 provider 欄位接受 'fake'
        patcher = patch.object(self.Log, '_selection_summary_provider',
                               lambda self: FAKE_SELECTION)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _logs(self):
        return self.env['note.summary.log'].search([('note_id', '=', self.note.id)])

    def test_sync_provider_writes_summary(self):
        calls = []

        def submit(note, instructions, transcript):
            calls.append((instructions, transcript))
            return 'done', '第一點\n第二點'

        with patch.object(self.Note, '_summary_fake_submit', submit, create=True):
            log = self.note._run_summary('fake')
        self.assertEqual(log.state, 'success')
        self.assertEqual(log.provider, 'fake')
        self.assertEqual(self.note.summary_state, 'done')
        self.assertIn('第一點', self.note.meeting_summary)
        # 指示與逐字稿分開給
        self.assertIn('{transcript}', calls[0][0])
        self.assertIn('下週一前完成報價', calls[0][1])

    def test_async_provider_pending_then_polled(self):
        self.note.summary_state = 'processing'
        with patch.object(self.Note, '_summary_fake_submit',
                          lambda note, i, t: ('pending', 'run-42'), create=True):
            log = self.note._run_summary('fake')
        self.assertEqual(log.state, 'pending')
        self.assertEqual(log.external_ref, 'run-42')
        self.assertEqual(self.note.summary_state, 'processing')

        refs = []

        def poll(note, ref):
            refs.append(ref)
            return 'done', '<p>摘要</p>'

        with patch.object(self.Note, '_summary_fake_poll', poll, create=True):
            self.env['note.note']._cron_poll_pending_summaries()
        self.assertEqual(refs, ['run-42'])
        self.assertEqual(log.state, 'success')
        self.assertEqual(self.note.summary_state, 'done')
        self.assertEqual(self.note.meeting_summary, '<p>摘要</p>')

    def test_pending_still_waiting(self):
        self.note.summary_state = 'processing'
        with patch.object(self.Note, '_summary_fake_submit',
                          lambda note, i, t: ('pending', 'run-1'), create=True):
            log = self.note._run_summary('fake')
        with patch.object(self.Note, '_summary_fake_poll',
                          lambda note, ref: ('pending', None), create=True):
            self.env['note.note']._cron_poll_pending_summaries()
        self.assertEqual(log.state, 'pending')
        self.assertEqual(self.note.summary_state, 'processing')

    def test_pending_times_out(self):
        with patch.object(self.Note, '_summary_fake_submit',
                          lambda note, i, t: ('pending', 'run-1'), create=True):
            log = self.note._run_summary('fake')
        log.started_at = fields.Datetime.now() - timedelta(hours=3)
        with patch.object(self.Note, '_summary_fake_poll',
                          lambda note, ref: ('pending', None), create=True):
            self.env['note.note']._cron_poll_pending_summaries()
        self.assertEqual(log.state, 'timeout')
        self.assertEqual(self.note.summary_state, 'error')

    def test_provider_module_removed_while_pending(self):
        with patch.object(self.Note, '_summary_fake_submit',
                          lambda note, i, t: ('pending', 'run-1'), create=True):
            log = self.note._run_summary('fake')
        # 沒有 _summary_fake_poll（例：服務商模組已解除安裝）
        self.env['note.note']._cron_poll_pending_summaries()
        self.assertEqual(log.state, 'config_error')
        self.assertEqual(self.note.summary_state, 'error')

    def test_provider_error_is_logged_and_retriable(self):
        def submit(note, instructions, transcript):
            raise SummaryError('provider_error', 'HTTP 503')

        with patch.object(self.Note, '_summary_fake_submit', submit, create=True):
            log = self.note._run_summary('fake')
        self.assertEqual(log.state, 'provider_error')
        self.assertTrue(log.retriable)
        self.assertEqual(self.note.summary_state, 'error')

    def test_empty_response(self):
        with patch.object(self.Note, '_summary_fake_submit',
                          lambda note, i, t: ('done', '   '), create=True):
            log = self.note._run_summary('fake')
        self.assertEqual(log.state, 'empty_response')

    def test_missing_provider_handler(self):
        log = self.note._run_summary('fake')
        self.assertEqual(log.state, 'config_error')

    def test_generate_requires_provider(self):
        self.env.company.summary_provider = False
        with self.assertRaises(Exception):
            self.note.action_generate_summary()

    def test_compose_helpers(self):
        Note = self.env['note.note']
        self.assertEqual(Note._compose_summary_prompt('指示\n{transcript}', '內容'), '指示\n內容')
        self.assertEqual(Note._compose_summary_prompt('指示', '內容'), '指示\n\n內容')
        self.assertEqual(Note._summary_instructions_only('指示\n## 逐字稿\n{transcript}'), '指示\n## 逐字稿')
