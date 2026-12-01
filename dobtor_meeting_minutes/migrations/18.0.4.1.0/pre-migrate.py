# -*- coding: utf-8 -*-
"""18.0.4.1.0 — 會議記錄新增可見範圍 meeting_visibility（invited／public，新建預設 public）。

既有記錄在此之前只有建立者看得到。若讓 ORM 建欄，會把欄位預設值 'public'
填進所有舊列 → 升級瞬間把每一份舊會議記錄公開給全公司。
所以先自己建欄、舊列一律設為 'invited'（建立者＋與會者／簽署人），
最接近原本的私密程度；建立者之後可自行改成全面公開。
ORM 看到欄位已存在就不會再回填預設值。冪等。
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'note_note' AND column_name = 'meeting_visibility'
    """)
    if cr.fetchone():
        return
    cr.execute("ALTER TABLE note_note ADD COLUMN meeting_visibility varchar")
    cr.execute("UPDATE note_note SET meeting_visibility = 'invited'")
