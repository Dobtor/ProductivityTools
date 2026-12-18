# -*- coding: utf-8 -*-

import base64
import importlib.util
from contextlib import contextmanager
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import file_path

from odoo.addons.dobtor_meeting_minutes.models.note_recording import TranscribeError


@tagged('post_install', '-at_install')
class TestTranscribeUsage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='usage_user', groups='base.group_user',
                                 email='usage@example.test', tz='Asia/Taipei')
        cls.manager = new_test_user(
            cls.env, login='usage_manager', groups='dobtor_mail_activity.group_activity_manager')
        cls.env.company.transcription_provider = 'assemblyai'
        cls.note = cls.env['note.note'].create({
            'name': 'Usage Meeting', 'note_type': 'meeting', 'user_id': cls.user.id})
        attachment = cls.env['ir.attachment'].create({
            'name': 'a.webm', 'datas': base64.b64encode(b'x'),
            'res_model': 'note.note', 'res_id': cls.note.id})
        cls.recording = cls.env['note.recording'].create({
            'note_id': cls.note.id, 'attachment_id': attachment.id, 'duration': 60.6,
            'record_start': '2026-12-10 01:00:00', 'file_format': 'webm', 'state': 'processing'})
        cls.Usage = cls.env['note.transcribe.usage']

    def _usage(self):
        return self.Usage.search([('recording_id', '=', self.recording.id)])

    def _log(self, state='success', **kw):
        return self.env['note.transcribe.log'].create({
            'recording_id': self.recording.id, 'provider': 'assemblyai', 'state': state, **kw})

    @contextmanager
    def _run_env(self):
        with patch.object(self.env.cr, 'commit'), patch.object(self.env.cr, 'rollback'):
            yield

    def test_success_snapshot(self):
        # UTC 17:30 在台灣已是隔天：日期要用當地時間
        self._log(audio_duration=60.6, started_at='2026-12-10 17:30:00')
        usage = self._usage()
        self.assertEqual(len(usage), 1)
        self.assertEqual(usage.user_email, 'usage@example.test')
        self.assertEqual(usage.title, self.recording.name)
        self.assertEqual(usage.model_code, 'universal-3-pro')
        self.assertEqual(usage.result, 'success')
        self.assertEqual(usage.audio_duration, 61)
        self.assertEqual(str(usage.used_date), '2026-12-11')

    def test_kept_after_log_and_recording_deleted(self):
        self._log()
        usage = self._usage()
        self.recording.unlink()
        self.assertTrue(usage.exists())
        self.assertFalse(usage.recording_id)
        self.assertTrue(usage.title)

    def test_real_failure_reason_is_recorded(self):
        """錯誤摘要自己出錯 → 真正原因沒寫進紀錄，半小時後才顯示成「工作程序停止」"""
        rec = self.recording.with_user(self.user)
        with self._run_env(), patch.object(
                type(rec), '_transcribe_segments',
                lambda r: (_ for _ in ()).throw(TranscribeError('config_error', 'account expired'))):
            rec._run_single_transcription(self.env.cr, rec.env)
        self.assertEqual(self.recording.state, 'error')
        self.assertIn('account expired', self.recording.error_message)
        self.assertEqual(self.recording.log_ids.mapped('state'), ['config_error'])
        usage = self._usage()
        self.assertEqual((usage.result, usage.failure_reason), ('failed', 'account expired'))

    def test_access(self):
        self._log()
        with self.assertRaises(AccessError):
            self.Usage.with_user(self.user).search([])
        usage = self._usage().with_user(self.manager)
        self.assertTrue(usage.read(['title']))
        with self.assertRaises(AccessError):
            usage.unlink()

    def test_list_columns_match_usage_report(self):
        """「匯出全部」輸出顯示中的欄位：順序就是使用量明細的七欄"""
        arch = self.Usage.get_view(self.env.ref(
            'dobtor_meeting_minutes.view_note_transcribe_usage_list').id, 'list')['arch']
        from lxml import etree
        shown = [f.get('name') for f in etree.fromstring(arch).findall('field') if not f.get('optional')]
        self.assertEqual(shown, ['user_email', 'title', 'model_code', 'result',
                                 'audio_duration', 'used_date', 'used_at'])

    def test_backfill_migration(self):
        self._log(state='timeout', audio_duration=60.6, started_at='2026-12-10 17:30:00')
        self.recording.state = 'done'
        self.env.flush_all()
        self.env.cr.execute('DELETE FROM note_transcribe_usage')
        self.env.invalidate_all()
        path = file_path('dobtor_meeting_minutes/migrations/18.0.4.12.0/post-migrate.py')
        spec = importlib.util.spec_from_file_location('usage_post_migrate', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, '18.0.4.11.0')
        usage = self._usage()
        self.assertEqual(sorted(usage.mapped('result')), ['failed', 'success'])
        failed = usage.filtered(lambda u: u.result == 'failed')
        self.assertEqual((failed.audio_duration, str(failed.used_date), failed.user_email),
                         (61, '2026-12-11', 'usage@example.test'))
        total = self.Usage.search_count([])
        module.migrate(self.env.cr, '18.0.4.11.0')
        self.assertEqual(self.Usage.search_count([]), total, '重跑不可重複補')
