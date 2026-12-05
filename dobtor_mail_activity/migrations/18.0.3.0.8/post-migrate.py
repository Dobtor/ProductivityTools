# -*- coding: utf-8 -*-
"""18.0.3.0.8：待辦表單的「文件」按鈕改叫「關聯」（只動中文）。

升級時 po 以 overwrite=False 載入，畫面上已有的中文不會被換掉 → 直接改 arch_db 的 zh_TW，
只換完整的按鈕文字 string="文件"；用 SQL 不經 ORM（只啟用中文的庫用 ORM 寫中文會連英文原文一起改）。
"""


def migrate(cr, version):
    cr.execute("""
        SELECT v.id, v.arch_db->>'zh_TW'
          FROM ir_ui_view v
          JOIN ir_model_data d ON d.model = 'ir.ui.view' AND d.res_id = v.id
         WHERE d.module = 'dobtor_mail_activity' AND v.arch_db ? 'zh_TW'
    """)
    for view_id, arch in cr.fetchall():
        new_arch = arch.replace('string="文件"', 'string="關聯"')
        if new_arch != arch:
            cr.execute("UPDATE ir_ui_view SET arch_db = jsonb_set(arch_db, '{zh_TW}', to_jsonb(%s::text)) WHERE id = %s",
                       (new_arch, view_id))
