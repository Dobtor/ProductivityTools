# -*- coding: utf-8 -*-


def migrate(cr, version):
    """把還留著的轉錄紀錄補進使用量明細（成功紀錄 30 天就會被清掉）。

    當時的模型代號沒有記錄，留空不猜。成功紀錄已被清掉、但錄音還在的也補一筆。
    """
    cr.execute("SELECT 1 FROM note_transcribe_usage LIMIT 1")
    if cr.fetchone():
        return
    cr.execute("""
        WITH src AS (
            SELECT l.recording_id, l.provider, l.error_message,
                   CASE WHEN l.state = 'success' THEN 'success' ELSE 'failed' END AS result,
                   l.audio_duration AS duration,
                   COALESCE(l.started_at, l.create_date) AS used_at
              FROM note_transcribe_log l
            UNION ALL
            SELECT r.id, r.transcription_provider, NULL, 'success', r.duration, r.create_date
              FROM note_recording r
             WHERE r.state = 'done'
               AND NOT EXISTS (SELECT 1 FROM note_transcribe_log l
                                WHERE l.recording_id = r.id AND l.state = 'success')
        )
        INSERT INTO note_transcribe_usage
            (user_email, title, result, audio_duration, used_at, used_date, provider,
             failure_reason, user_id, company_id, note_id, recording_id,
             create_uid, write_uid, create_date, write_date)
        SELECT COALESCE(p.email, u.login), r.name, s.result, ROUND(COALESCE(s.duration, 0)::numeric),
               s.used_at,
               (s.used_at AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(p.tz, 'Asia/Taipei'))::date,
               s.provider, s.error_message, u.id, u.company_id, n.id, r.id,
               1, 1, NOW() AT TIME ZONE 'UTC', NOW() AT TIME ZONE 'UTC'
          FROM src s
          JOIN note_recording r ON r.id = s.recording_id
          JOIN note_note n ON n.id = r.note_id
          LEFT JOIN res_users u ON u.id = COALESCE(n.user_id, r.create_uid)
          LEFT JOIN res_partner p ON p.id = u.partner_id
    """)
