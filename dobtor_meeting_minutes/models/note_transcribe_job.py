# -*- coding: utf-8 -*-
"""轉錄 Job 佇列模型

提供持久化的工作佇列，支援：
- 崩潰生還（at-least-once）：Odoo 重啟後 pending jobs 仍存在
- Atomic 認領：多個 worker 用 PostgreSQL FOR UPDATE SKIP LOCKED 安全競爭
- Self-healing：stale running jobs 被 cleanup cron 重設為 pending
- 觀測性：Dashboard 可看所有進行中/失敗工作

設計哲學：不取代現有 thread 即時處理，而是作為持久化層：
- action_transcribe 先 create Job（commit），再 spawn thread
- Thread 若立即失敗/死亡，job 仍在佇列
- Cron 定期 claim pending jobs，重啟 thread 處理
"""
import logging
import os
import threading
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class NoteTranscribeJob(models.Model):
    _name = 'note.transcribe.job'
    _description = 'Transcription Background Job'
    _order = 'priority desc, scheduled_at, id'

    recording_id = fields.Many2one(
        'note.recording',
        required=True,
        ondelete='cascade',
        index=True,
    )
    note_id = fields.Many2one(
        'note.note',
        related='recording_id.note_id',
        store=True,
        index=True,
    )
    company_id = fields.Many2one(
        'res.company',
        default=lambda self: self.env.company,
        index=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Requested By',
        default=lambda self: self.env.user,
    )

    state = fields.Selection([
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('done', 'Done'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ], default='pending', required=True, index=True)

    priority = fields.Integer(default=10, index=True)
    scheduled_at = fields.Datetime(
        default=fields.Datetime.now,
        required=True, index=True,
        help='Job becomes eligible at this time (for delayed retry).',
    )
    picked_at = fields.Datetime(help='When a worker atomically claimed this job.')
    started_at = fields.Datetime()
    ended_at = fields.Datetime()
    worker_pid = fields.Integer()
    heartbeat_at = fields.Datetime(
        compute='_compute_heartbeat_at',
        help='Last sign of life from the worker processing this job. A job whose heartbeat '
             'stops (worker restarted by a deployment, crashed…) is put back in the queue.')
    reclaim_count = fields.Integer(
        help='How many times the job was interrupted and put back in the queue.')

    error_message = fields.Text()
    log_id = fields.Many2one(
        'note.transcribe.log',
        string='Final Log',
        help='Populated after execution with the resulting log entry.',
    )

    def init(self):
        # 心跳另放一張表：處理中的工作會在長交易裡寫 job 列，心跳若也寫 job 列，
        # 兩邊會互撞（could not serialize access due to concurrent update）。
        self.env.cr.execute("""
            CREATE TABLE IF NOT EXISTS note_transcribe_heartbeat (
                job_id INTEGER PRIMARY KEY,
                beat_at TIMESTAMP NOT NULL
            )
        """)

    def _compute_heartbeat_at(self):
        beats = {}
        if self.ids:
            self.env.cr.execute(
                "SELECT job_id, beat_at FROM note_transcribe_heartbeat WHERE job_id IN %s",
                (tuple(self.ids),))
            beats = dict(self.env.cr.fetchall())
        for job in self:
            job.heartbeat_at = beats.get(job.id, False)

    @staticmethod
    def _beat(cr, job_ids):
        if job_ids:
            cr.execute("""
                INSERT INTO note_transcribe_heartbeat (job_id, beat_at)
                SELECT unnest(%s::int[]), (NOW() AT TIME ZONE 'UTC')
                ON CONFLICT (job_id) DO UPDATE SET beat_at = EXCLUDED.beat_at
            """, (list(job_ids),))

    @api.constrains('recording_id', 'state')
    def _check_unique_active_job(self):
        """No two active (pending/running) jobs for the same recording"""
        for job in self:
            if job.state not in ('pending', 'running'):
                continue
            dup = self.search([
                ('id', '!=', job.id),
                ('recording_id', '=', job.recording_id.id),
                ('state', 'in', ('pending', 'running')),
            ], limit=1)
            if dup:
                raise UserError(_(
                    'Another active job already exists for this recording (job #%s).',
                    dup.id,
                ))

    @api.model
    def create_for_recordings(self, recordings, priority=10):
        """Create pending jobs for the given recordings (skip if already active)."""
        if not recordings:
            return self.browse()
        existing = self.search([
            ('recording_id', 'in', recordings.ids),
            ('state', 'in', ('pending', 'running')),
        ])
        already = set(existing.mapped('recording_id.id'))
        to_create = [
            {'recording_id': rec.id, 'priority': priority}
            for rec in recordings if rec.id not in already
        ]
        if to_create:
            return self.create(to_create)
        return self.browse()

    @api.model
    def claim_pending(self, limit=5):
        """Atomically claim up to ``limit`` pending jobs.

        Uses PostgreSQL's ``FOR UPDATE SKIP LOCKED`` so multiple workers
        (threads or cron jobs) can safely compete without double-processing.

        Caller must commit the claim before long-running work.
        """
        # Guard: require Postgres (always true for Odoo)
        self.env.cr.execute("""
            SELECT id FROM note_transcribe_job
            WHERE state = 'pending'
              AND scheduled_at <= (NOW() AT TIME ZONE 'UTC')
            ORDER BY priority DESC, scheduled_at ASC, id ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
        """, (limit,))
        ids = [r[0] for r in self.env.cr.fetchall()]
        if not ids:
            return self.browse()
        jobs = self.browse(ids)
        jobs.write({
            'state': 'running',
            'picked_at': fields.Datetime.now(),
            'worker_pid': os.getpid(),
        })
        self._beat(self.env.cr, jobs.ids)
        return jobs

    @api.model
    def _claim_for_recording(self, recording_id):
        """認領這筆錄音的 pending 工作（呼叫端要接著 commit）。

        回傳空集合＝沒有可認領的：已被佇列排程認領、已完成，或使用者按了停止。
        ★ 呼叫端拿到空集合就要跳過，不可「反正再轉一次」—— 同一段會被轉兩次、多花額度。
        """
        self.flush_model(['recording_id', 'state'])
        self.env.cr.execute("""
            SELECT id FROM note_transcribe_job
             WHERE recording_id = %s AND state = 'pending'
             ORDER BY id DESC LIMIT 1
               FOR UPDATE SKIP LOCKED
        """, (recording_id,), log_exceptions=False)
        row = self.env.cr.fetchone()
        if not row:
            return self.browse()
        job = self.browse(row[0])
        job.invalidate_recordset()
        job.write({
            'state': 'running',
            'picked_at': fields.Datetime.now(),
            'worker_pid': os.getpid(),
        })
        self.env.flush_all()
        self._beat(self.env.cr, job.ids)
        return job

    def _mark_done(self, log=None):
        self.ensure_one()
        vals = {'state': 'done', 'ended_at': fields.Datetime.now()}
        if log:
            vals['log_id'] = log.id
        self.write(vals)

    def _mark_failed(self, error_message, log=None):
        self.ensure_one()
        vals = {
            'state': 'failed',
            'ended_at': fields.Datetime.now(),
            'error_message': (error_message or '')[:4000],
        }
        if log:
            vals['log_id'] = log.id
        self.write(vals)

    def action_cancel(self):
        """Cancel pending/running jobs (manual admin action)"""
        for job in self:
            if job.state not in ('pending', 'running'):
                raise UserError(_('Only pending or running jobs can be cancelled.'))
        self.write({
            'state': 'cancelled',
            'ended_at': fields.Datetime.now(),
        })
        return True

    def action_requeue(self):
        """Reset failed/cancelled job back to pending"""
        for job in self:
            if job.state not in ('failed', 'cancelled'):
                raise UserError(_('Only failed or cancelled jobs can be requeued.'))
        self.write({
            'state': 'pending',
            'picked_at': False,
            'started_at': False,
            'ended_at': False,
            'worker_pid': 0,
            'error_message': False,
            'scheduled_at': fields.Datetime.now(),
        })
        return True

    # ===== 心跳：處理中的工作每 HEARTBEAT_SECONDS 秒回報一次 =====
    HEARTBEAT_SECONDS = 30
    STALE_HEARTBEAT_MINUTES = 3
    MAX_RECLAIMS = 3

    @classmethod
    def _start_heartbeat(cls, db_name, job_ids):
        """在獨立 thread 定期更新 heartbeat_at；回傳 stop()。

        行程被重啟（部署、OOM、worker 回收）時心跳跟著停 → reclaim cron 幾分鐘內就會接手，
        不必等「處理逾時」。PID 在容器重啟後會被重用，不能拿來判斷。
        """
        import odoo
        stop = threading.Event()
        ids = tuple(job_ids)

        def beat():
            registry = odoo.registry(db_name)
            while True:
                try:
                    with registry.cursor() as cr:
                        cls._beat(cr, ids)
                except Exception:  # noqa: BLE001 — 心跳失敗不影響辨識本身
                    _logger.warning('[queue] heartbeat update failed for jobs %s', ids, exc_info=True)
                if stop.wait(cls.HEARTBEAT_SECONDS):
                    return

        if ids:
            threading.Thread(target=beat, daemon=True, name='transcribe-heartbeat').start()
        return stop.set

    @api.model
    def _cron_reclaim_stale_jobs(self):
        """心跳停止的 running 工作放回佇列（被打斷 MAX_RECLAIMS 次就判定失敗）。

        沒有心跳欄位的舊工作（升級前認領的）以 picked_at 判斷。
        """
        now = fields.Datetime.now()
        cutoff = now - timedelta(minutes=self.STALE_HEARTBEAT_MINUTES)
        self.env.cr.execute("""
            DELETE FROM note_transcribe_heartbeat h
             WHERE NOT EXISTS (SELECT 1 FROM note_transcribe_job j
                                WHERE j.id = h.job_id AND j.state = 'running')
        """)
        self.env.cr.execute("""
            SELECT j.id FROM note_transcribe_job j
              LEFT JOIN note_transcribe_heartbeat h ON h.job_id = j.id
             WHERE j.state = 'running'
               AND COALESCE(h.beat_at, j.picked_at, j.create_date) < %s
        """, (cutoff,))
        stale = self.browse([r[0] for r in self.env.cr.fetchall()])
        if not stale:
            return
        give_up = stale.filtered(lambda j: j.reclaim_count + 1 >= self.MAX_RECLAIMS)
        requeue = stale - give_up
        _logger.info('[queue] reclaiming %d stale jobs, giving up on %d', len(requeue), len(give_up))
        for job in requeue:
            job.write({
                'state': 'pending',
                'picked_at': False,
                'worker_pid': 0,
                'reclaim_count': job.reclaim_count + 1,
                'error_message': _('Worker stopped (server restarted or crashed) — requeued.'),
                'scheduled_at': now,
            })
        if requeue:
            self.env.cr.execute("DELETE FROM note_transcribe_heartbeat WHERE job_id IN %s",
                                (tuple(requeue.ids),))
        if give_up:
            message = _('Processing was interrupted %s times (the server restarted). '
                        'Please start transcription again.', self.MAX_RECLAIMS)
            give_up.write({'state': 'failed', 'ended_at': now, 'error_message': message,
                           'reclaim_count': self.MAX_RECLAIMS})
            recordings = give_up.recording_id.filtered(lambda r: r.state == 'processing')
            # 寫一筆 stale_worker 紀錄：畫面才會出現「重試」按鈕、歷程也看得到原因
            self.env['note.transcribe.log'].create([{
                'recording_id': rec.id,
                'provider': rec._effective_transcription_provider(),
                'attempt_no': rec._next_attempt_no(),
                'state': 'stale_worker',
                'error_message': message,
                'audio_bytes': rec.file_size or 0,
                'audio_duration': rec.duration or 0,
                'started_at': rec.write_date,
                'ended_at': now,
            } for rec in recordings])
            recordings.write({'state': 'error', 'error_message': message})
            for note in recordings.note_id:
                note._recompute_transcript_state()

    @api.model
    def _cron_process_queue(self, limit=3):
        """定期 drain queue — 接手任何未被 thread 即時處理的 pending jobs"""
        jobs = self.claim_pending(limit=limit)
        if not jobs:
            return
        self.env.cr.commit()
        # 各 job 的 recording 重新走 action_transcribe，但避免重複建 job
        # ★ 不可只挑「非 processing」的錄音：被中斷的錄音狀態仍是 processing，
        #   排除掉就沒人處理、工作卡在 running，又被回收、再被認領……永遠轉圈。
        threading.Thread(
            target=self._drain_worker,
            args=(self.env.cr.dbname, self.env.uid, jobs.ids),
            daemon=True,
        ).start()

    @api.model
    def _drain_worker(self, db_name, uid, job_ids):
        """Thread worker: 處理已 claim 的 jobs"""
        import odoo
        registry = odoo.registry(db_name)
        stop_heartbeat = self._start_heartbeat(db_name, job_ids)
        try:
            self._drain_jobs(registry, uid, job_ids)
        finally:
            stop_heartbeat()

    @api.model
    def _drain_jobs(self, registry, uid, job_ids):
        with registry.cursor() as cr:
            env = api.Environment(cr, uid, {})
            jobs = env['note.transcribe.job'].browse(job_ids).exists()
            for job in jobs:
                if job.state != 'running':
                    continue
                rec = job.recording_id
                if not rec.exists():
                    job.write({
                        'state': 'failed',
                        'error_message': 'Recording deleted',
                        'ended_at': fields.Datetime.now(),
                    })
                    cr.commit()
                    continue
                # Mark recording as processing (if not already)
                if rec.state != 'processing':
                    rec.write({'state': 'processing', 'error_message': False})
                    cr.commit()
                # Run the existing per-recording flow
                try:
                    rec._run_single_transcription(cr, env)
                    # 根據 recording 的結果設 job 狀態
                    rec.invalidate_recordset(['state'])
                    if rec.state == 'done':
                        job._mark_done(rec.latest_log_id)
                    else:
                        job._mark_failed(
                            rec.error_message or 'Unknown error',
                            rec.latest_log_id,
                        )
                    cr.commit()
                except Exception as e:
                    cr.rollback()
                    env.invalidate_all()
                    _logger.exception('[queue] drain worker failed for job %s', job.id)
                    try:
                        job._mark_failed(str(e))
                        cr.commit()
                    except Exception:
                        cr.rollback()
