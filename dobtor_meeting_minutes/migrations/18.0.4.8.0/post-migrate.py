# -*- coding: utf-8 -*-
"""說話者對應改為分段；沒轉完的會議記錄不再標成「完成」。

服務商逐段錄音各自編說話者號碼，原本「一場一組」的對應會把不同人套成同一個名字。
"""


def migrate(cr, version):
    # 只有一段錄音的會議：舊對應直接掛到那一段
    cr.execute("""
        UPDATE note_speaker_mapping m SET recording_id = one.rec
          FROM (SELECT note_id, MIN(recording_id) AS rec FROM note_transcript_segment
                 WHERE recording_id IS NOT NULL
                 GROUP BY note_id HAVING COUNT(DISTINCT recording_id) = 1) one
         WHERE m.note_id = one.note_id AND m.recording_id IS NULL
    """)
    # 多段的會議：沒填名字的舊對應沒有保留價值；填過的留著當「整場」對應（分段的優先）
    cr.execute("""
        DELETE FROM note_speaker_mapping m
         WHERE m.recording_id IS NULL AND m.partner_id IS NULL
           AND COALESCE(m.display_name_override, '') = ''
           AND EXISTS (SELECT 1 FROM note_transcript_segment s
                        WHERE s.note_id = m.note_id AND s.recording_id IS NOT NULL)
    """)
    cr.execute("""
        INSERT INTO note_speaker_mapping (note_id, recording_id, speaker_label,
                                          create_uid, write_uid, create_date, write_date)
        SELECT DISTINCT s.note_id, s.recording_id, s.speaker_label, 1, 1,
               NOW() AT TIME ZONE 'UTC', NOW() AT TIME ZONE 'UTC'
          FROM note_transcript_segment s
         WHERE s.recording_id IS NOT NULL AND s.speaker_label IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM note_speaker_mapping m
                            WHERE m.note_id = s.note_id AND m.recording_id = s.recording_id
                              AND m.speaker_label = s.speaker_label)
    """)
    cr.execute("""
        UPDATE note_note n SET transcript_state = 'partial'
         WHERE n.transcript_state = 'done'
           AND EXISTS (SELECT 1 FROM note_recording r WHERE r.note_id = n.id AND r.state = 'uploaded')
    """)
