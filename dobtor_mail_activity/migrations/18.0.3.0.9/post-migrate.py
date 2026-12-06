# -*- coding: utf-8 -*-
"""18.0.3.0.9：待辦表單的「相關資訊」區塊改叫「參考資料」（只動這個表單的中文）。

英文原文改成 Reference Materials；升級時 po 以 overwrite=False 載入，舊庫的中文可能停在「相關資訊」
或新英文原文 → 直接改 arch_db 的 zh_TW，只換完整的 string 屬性值，不經 ORM。
其他精靈仍用「相關資訊」，不動。
"""


def migrate(cr, version):
    cr.execute("""
        SELECT v.id, v.arch_db->>'zh_TW'
          FROM ir_ui_view v
          JOIN ir_model_data d ON d.model = 'ir.ui.view' AND d.res_id = v.id
         WHERE d.module = 'dobtor_mail_activity' AND d.name = 'mail_activity_view_form_schedule'
           AND v.arch_db ? 'zh_TW'
    """)
    for view_id, arch in cr.fetchall():
        new_arch = arch.replace('string="相關資訊"', 'string="參考資料"').replace(
            'string="Reference Materials"', 'string="參考資料"')
        if new_arch != arch:
            cr.execute("UPDATE ir_ui_view SET arch_db = jsonb_set(arch_db, '{zh_TW}', to_jsonb(%s::text)) WHERE id = %s",
                       (new_arch, view_id))
