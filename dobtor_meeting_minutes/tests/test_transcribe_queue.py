# -*- coding: utf-8 -*-
"""辨識工作佇列的自我修復：部署重啟中斷的工作要自動接手，不可永遠停在「處理中」。"""
import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests.common import TransactionCase, tagged

QUEUE = 'odoo.addons.dobtor_meeting_minutes.models.note_transcribe_job'


@tagged('post_install', '-at_install')
class TestTranscribeQueue(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.transcription_provider = cls.env.company.transcription_provider or 'assemblyai'
        cls.note = cls.env['note.note'].create({'memo': '<p>m</p>', 'note_type': 'meeting'})
        cls.Job = cls.env['note.transcribe.job']

    def _recording(self):
        att = self.env['ir.attachment'].create({
            'name': 'a.webm', 'type': 'binary', 'datas': base64.b64encode(b'x'),
            'res_model': 'note.note', 'res_id': self.note.id})
        rec = self.env['note.recording'].create({
            'note_id': self.note.id, 'attachment_id': att.id, 'file_format': 'webm',
            'state': 'processing'})
        self.note.transcript_state = 'processing'
        return rec

    def _running_job(self, rec, heartbeat_ago=None, picked_ago=60, reclaims=0):
        now = fields.Datetime.now()
        job = self.Job.create({
            'recording_id': rec.id, 'state': 'running', 'reclaim_count': reclaims,
            'picked_at': now - timedelta(minutes=picked_ago),
        })
        if heartbeat_ago is not None:
            self.env.cr.execute(
                "INSERT INTO note_transcribe_heartbeat (job_id, beat_at) VALUES (%s, %s)",
                (job.id, now - timedelta(minutes=heartbeat_ago)))
        return job

    def test_stopped_heartbeat_is_requeued(self):
        job = self._running_job(self._recording(), heartbeat_ago=10)
        self.Job._cron_reclaim_stale_jobs()
        self.assertEqual(job.state, 'pending')
        self.assertEqual(job.reclaim_count, 1)
        self.assertFalse(job.heartbeat_at)

    def test_live_heartbeat_is_left_alone(self):
        """長時間處理（例如供應商排隊 20 分鐘）只要心跳還在就不回收"""
        job = self._running_job(self._recording(), heartbeat_ago=0, picked_ago=60)
        self.Job._cron_reclaim_stale_jobs()
        self.assertEqual(job.state, 'running')

    def test_legacy_job_without_heartbeat_uses_picked_at(self):
        """升級前就卡住的工作（沒有心跳欄位）也要被接手"""
        job = self._running_job(self._recording(), heartbeat_ago=None, picked_ago=57)
        self.Job._cron_reclaim_stale_jobs()
        self.assertEqual(job.state, 'pending')

    def test_gives_up_after_repeated_interruptions(self):
        rec = self._recording()
        job = self._running_job(rec, heartbeat_ago=10, reclaims=self.Job.MAX_RECLAIMS - 1)
        self.Job._cron_reclaim_stale_jobs()
        self.assertEqual(job.state, 'failed')
        self.assertEqual(rec.state, 'error')
        self.assertIn('interrupted', rec.error_message)
        self.assertEqual(rec.latest_log_id.state, 'stale_worker')
        self.assertTrue(rec.can_retry, '使用者要看得到「重試」')
        self.assertNotEqual(self.note.transcript_state, 'processing')

    def test_process_queue_starts_worker_even_if_recording_still_processing(self):
        """被中斷的錄音狀態仍是 processing；舊程式會跳過它 → 工作永遠卡住"""
        rec = self._recording()
        job = self.Job.create({'recording_id': rec.id, 'state': 'pending',
                               'scheduled_at': fields.Datetime.now() - timedelta(hours=1)})
        started = []
        with patch(QUEUE + '.threading.Thread') as Thread, \
                patch.object(self.env.cr, 'commit'):
            Thread.return_value.start.side_effect = lambda: started.append(True)
            self.Job._cron_process_queue()
        self.assertEqual(job.state, 'running')
        self.assertTrue(job.heartbeat_at, '認領時就記心跳，避免剛認領就被回收')
        self.assertEqual(started, [True])
        self.assertEqual(Thread.call_args.kwargs['args'][2], [job.id])

    def test_cancel_processing_cancels_queued_job(self):
        rec = self._recording()
        job = self._running_job(rec, heartbeat_ago=0)
        rec.action_cancel_processing()
        self.assertEqual(job.state, 'cancelled')
        self.assertEqual(rec.state, 'error')
        self.Job._cron_reclaim_stale_jobs()
        self.assertEqual(job.state, 'cancelled', '取消後不可再被放回佇列')

    def test_stale_recording_cleanup_leaves_queued_recordings_to_the_queue(self):
        rec = self._recording()
        self._running_job(rec, heartbeat_ago=0)
        self.env.cr.execute("UPDATE note_recording SET write_date = %s WHERE id = %s",
                            (fields.Datetime.now() - timedelta(hours=2), rec.id))
        rec.invalidate_recordset()
        self.env['note.recording']._cron_cleanup_stale_processing()
        self.assertEqual(rec.state, 'processing')

    def test_heartbeat_helper_with_no_jobs(self):
        stop = self.Job._start_heartbeat(self.env.cr.dbname, [])
        stop()
