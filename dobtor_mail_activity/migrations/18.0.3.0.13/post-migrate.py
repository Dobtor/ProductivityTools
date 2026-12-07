# -*- coding: utf-8 -*-
"""排程來源的選項改成白話（使用者 12/08）：週計畫內、臨時加入、延期後重排、從別處轉來。

英文原文換成專用字串，避免和其他欄位共用翻譯；升級時 po 以 overwrite=False 載入，
既有庫的中文不會更新 → 這裡直接用 SQL 寫入 zh_TW（不經 ORM，避免只啟用中文的庫連英文一起改）。
"""

LABELS = {
    'selection__mail_activity__schedule_origin__planned': '週計畫內',
    'selection__weekly_report_review_line__source__planned': '週計畫內',
    'selection__mail_activity__schedule_origin__inserted': '臨時加入',
    'selection__weekly_report_review_line__source__inserted': '臨時加入',
    'selection__mail_activity__schedule_origin__postponed': '延期後重排',
    'selection__mail_activity__schedule_origin__transferred': '從別處轉來',
}


def migrate(cr, version):
    if not version:
        return
    for xmlid, label in LABELS.items():
        cr.execute("""
            UPDATE ir_model_fields_selection s
               SET name = COALESCE(s.name, '{}'::jsonb) || jsonb_build_object('zh_TW', %s)
              FROM ir_model_data d
             WHERE d.module = 'dobtor_mail_activity' AND d.name = %s
               AND d.model = 'ir.model.fields.selection' AND d.res_id = s.id
        """, (label, xmlid))
