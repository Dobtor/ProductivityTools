# -*- coding: utf-8 -*-
"""重新啟用辨識佇列的自我修復排程。

這幾支排程設計上是常駐的（cron_data.xml active=True），但資料檔是 noupdate，
既有資料庫上若曾被停用（admin 自 2026-08 起停用），升級不會改回來 →
部署重啟中斷的辨識工作永遠沒人接手，畫面一直停在「處理中」。
同時清掉失敗計數，避免剛啟用又因舊的失敗紀錄被 Odoo 自動停用。
"""

CRONS = (
    'ir_cron_reclaim_stale_jobs',
    'ir_cron_process_job_queue',
    'ir_cron_cleanup_stale_processing',
    'ir_cron_cleanup_old_logs',
)


def migrate(cr, version):
    cr.execute("""
        UPDATE ir_cron c
           SET active = TRUE, failure_count = 0, first_failure_date = NULL,
               nextcall = (NOW() AT TIME ZONE 'UTC')
          FROM ir_model_data d
         WHERE d.model = 'ir.cron' AND d.res_id = c.id
           AND d.module = 'dobtor_meeting_minutes' AND d.name IN %s
    """, (CRONS,))
    # 心跳回收改為每 2 分鐘（部署重啟後約 5 分鐘內接手）
    cr.execute("""
        UPDATE ir_cron c SET interval_number = 2, interval_type = 'minutes'
          FROM ir_model_data d
         WHERE d.model = 'ir.cron' AND d.res_id = c.id
           AND d.module = 'dobtor_meeting_minutes' AND d.name = 'ir_cron_reclaim_stale_jobs'
    """)
