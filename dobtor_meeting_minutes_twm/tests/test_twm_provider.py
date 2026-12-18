# -*- coding: utf-8 -*-
"""台灣大服務商接到會議記錄：辨識結果轉段落、錯誤分類、摘要送法。"""

import base64
from unittest.mock import patch

from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.dobtor_meeting_minutes.models.note_recording import TranscribeError
from odoo.addons.dobtor_twm_speech.services.asr_client import TwmAsrClient, TwmError

CLIENT = 'odoo.addons.dobtor_twm_speech.services.asr_client.TwmAsrClient'
SLEEP = 'odoo.addons.dobtor_meeting_minutes_twm.models.note_recording.time.sleep'


@tagged('post_install', '-at_install')
class TestTwmProvider(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.account = cls.env['twm.speech.account'].create({
            'name': 'POC', 'service': 'asr', 'base_url': 'https://asr.example.test',
            'username': 'u', 'password': 'p', 'delete_remote_task': True,
        })
        cls.company = cls.env.company
        cls.company.write({
            'twm_account_id': cls.account.id,
            'twm_convert_audio': False,
            'twm_asr_model_name': 'bronci-e-model-taigi-20260301',
            'transcription_provider': 'twm',
            'summary_provider': 'twm',
            'twm_summary_model': 'llm-1',
            'twm_summary_model_provider': 'twm',
        })
        cls.note = cls.env['note.note'].create({'name': 'TWM Meeting', 'note_type': 'meeting'})
        attachment = cls.env['ir.attachment'].create({
            'name': 'a.mp3', 'type': 'binary',
            'datas': base64.b64encode(b'fake mp3'),
            'res_model': 'note.note', 'res_id': cls.note.id,
        })
        cls.recording = cls.env['note.recording'].create({
            'note_id': cls.note.id, 'attachment_id': attachment.id,
            'duration': 5.0, 'file_format': 'mp3', 'file_size': 8,
        })

    def test_transcribe_polls_and_maps_segments(self):
        statuses = iter([{'status': 13}, {'status': 3}])
        with patch(f'{CLIENT}.create_task', return_value=99) as create, \
                patch(f'{CLIENT}.get_task', side_effect=lambda tid: next(statuses)), \
                patch(f'{CLIENT}.get_segments', return_value=[
                    {'start': 0.0, 'end': 1.5, 'text': '大家好', 'speaker': 'speaker_1'},
                    {'start': 2.0, 'end': 3.0, 'text': '了解', 'speaker': 'speaker_2'},
                    {'start': 3.5, 'end': 4.0, 'text': '好', 'speaker': None}]), \
                patch(f'{CLIENT}.delete_task') as delete, \
                patch(SLEEP):
            segments = self.recording._transcribe_twm()
        self.assertEqual([s['speaker'] for s in segments], ['speaker_1', 'speaker_2', 'SPEAKER_00'])
        self.assertEqual(segments[0], {
            'speaker': 'speaker_1', 'start': 0.0, 'end': 1.5, 'text': '大家好', 'confidence': 0,
        })
        args = create.call_args
        self.assertEqual(args.kwargs['model_name'], 'bronci-e-model-taigi-20260301')
        self.assertEqual(args.args[0], b'fake mp3')
        self.assertTrue(args.args[1].endswith('.mp3'))
        delete.assert_called_once_with(99)

    def test_failed_task_raises(self):
        with patch(f'{CLIENT}.create_task', return_value=5), \
                patch(f'{CLIENT}.get_task', return_value={'status': 4, 'resultComment': 'bad audio'}):
            with self.assertRaises(TranscribeError) as ctx:
                self.recording._transcribe_twm()
        self.assertEqual(ctx.exception.code, 'http_error')
        self.assertIn('bad audio', ctx.exception.message)

    def test_upload_network_error_is_upload_failed(self):
        with patch(f'{CLIENT}.create_task', side_effect=TwmError('network', 'down')):
            with self.assertRaises(TranscribeError) as ctx:
                self.recording._transcribe_twm()
        self.assertEqual(ctx.exception.code, 'upload_failed')

    def test_auth_error_is_config_error(self):
        with patch(f'{CLIENT}.create_task', side_effect=TwmError('auth', 'bad password')):
            with self.assertRaises(TranscribeError) as ctx:
                self.recording._transcribe_twm()
        self.assertEqual(ctx.exception.code, 'config_error')

    def test_model_required(self):
        self.company.twm_asr_model_name = False
        with patch(f'{CLIENT}.create_task') as create:
            with self.assertRaises(TranscribeError) as ctx:
                self.recording._transcribe_twm()
        self.assertEqual(ctx.exception.code, 'config_error')
        create.assert_not_called()

    def test_segments_retried_when_not_ready(self):
        segs = iter([TwmError('remote', 'SRT file  was not found'),
                     [{'start': 0.0, 'end': 1.0, 'text': '好', 'speaker': 'speaker_1'}]])

        def get_segments(tid):
            v = next(segs)
            if isinstance(v, Exception):
                raise v
            return v

        with patch(f'{CLIENT}.create_task', return_value=1), \
                patch(f'{CLIENT}.get_task', return_value={'status': 3}), \
                patch(f'{CLIENT}.get_segments', side_effect=get_segments), \
                patch(f'{CLIENT}.delete_task'), patch(SLEEP):
            segments = self.recording._transcribe_twm()
        self.assertEqual(len(segments), 1)

    def test_summary_api_missing_is_config_error(self):
        self.env['note.transcript.segment'].create({
            'note_id': self.note.id, 'recording_id': self.recording.id,
            'speaker_label': 'speaker_1', 'time_start': 0, 'time_end': 2, 'text': 'x',
        })
        with patch(f'{CLIENT}.summarize', side_effect=TwmError('http', 'no api', http_status=404)):
            log = self.note._run_summary('twm')
        self.assertEqual(log.state, 'config_error')
        self.assertFalse(log.retriable)

    def test_missing_account_is_config_error(self):
        self.company.twm_account_id = False
        with self.assertRaises(TranscribeError) as ctx:
            self.recording._transcribe_twm()
        self.assertEqual(ctx.exception.code, 'config_error')

    def test_dispatch_uses_twm(self):
        with patch.object(type(self.recording), '_transcribe_twm', return_value=[]) as twm:
            self.recording.action_transcribe()
            self.recording._process_transcription()
        self.assertEqual(self.recording.transcription_provider, 'twm')
        twm.assert_called_once()

    def test_summary_sends_instructions_and_text_separately(self):
        self.env['note.transcript.segment'].create({
            'note_id': self.note.id, 'recording_id': self.recording.id,
            'speaker_label': 'SPEAKER_00', 'time_start': 0, 'time_end': 2, 'text': '決定下週上線',
        })
        with patch(f'{CLIENT}.summarize', return_value='重點：下週上線') as summarize:
            log = self.note._run_summary('twm')
        self.assertEqual(log.state, 'success')
        self.assertEqual(log.provider, 'twm')
        model, provider, text = summarize.call_args.args
        self.assertEqual((model, provider), ('llm-1', 'twm'))
        self.assertIn('決定下週上線', text)
        prompt = summarize.call_args.kwargs['prompt']
        self.assertNotIn('{transcript}', prompt)
        self.assertNotIn('決定下週上線', prompt)
        self.assertIn('下週上線', self.note.meeting_summary)

    def test_summary_requires_model(self):
        self.env['note.transcript.segment'].create({
            'note_id': self.note.id, 'recording_id': self.recording.id,
            'speaker_label': 'SPEAKER_00', 'time_start': 0, 'time_end': 2, 'text': 'x',
        })
        self.company.twm_summary_model = False
        log = self.note._run_summary('twm')
        self.assertEqual(log.state, 'config_error')

    def test_convert_skipped_without_ffmpeg(self):
        self.company.twm_convert_audio = True
        self.recording.file_format = 'webm'
        with patch('odoo.addons.dobtor_meeting_minutes_twm.models.note_recording.shutil.which',
                   return_value=None):
            audio, name, mime = self.recording._twm_prepare_audio(self.company)
        self.assertEqual(audio, b'fake mp3')
        self.assertTrue(name.endswith('.webm'))

    def test_client_class_used(self):
        self.assertIsInstance(self.account._asr_client(), TwmAsrClient)

    def test_plain_user_can_transcribe(self):
        """帳號只有系統管理員讀得到；一般同仁轉錄時不可因此被擋"""
        user = new_test_user(self.env, login='twm_plain', groups='base.group_user')
        self.note.user_id = user
        self.env.invalidate_all()
        with patch(f'{CLIENT}.create_task', return_value=1), \
                patch(f'{CLIENT}.get_task', return_value={'status': 3}), \
                patch(f'{CLIENT}.get_segments', return_value=[]), \
                patch(f'{CLIENT}.delete_task'):
            self.assertEqual(self.recording.with_user(user)._transcribe_twm(), [])

    def test_usage_records_model(self):
        self.env['note.transcribe.log'].create({
            'recording_id': self.recording.id, 'provider': 'twm', 'state': 'success', 'audio_duration': 5})
        usage = self.env['note.transcribe.usage'].search([('recording_id', '=', self.recording.id)])
        self.assertEqual(usage.model_code, 'bronci-e-model-taigi-20260301')
