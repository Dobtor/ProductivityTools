# -*- coding: utf-8 -*-
"""18.0.3.0.7：按鈕改名（只動中文）。

- 清單批次「合併待辦」→「併入」
- 「重新指派」→「改派」、「重新指派待辦」→「改派」、「取消待辦」→「取消」

升級時 po 以 overwrite=False 載入，資料庫已有的中文不會被換掉 → 直接改 jsonb。
只換仍是舊譯名的值，使用者自行改過的不動；用 SQL 不經 ORM（只啟用中文的庫用 ORM 寫中文會連英文原文一起改）。
"""

ACTIONS = {
    'action_mail_activity_merge_wizard': ('合併待辦', '併入'),
    'action_mail_activity_reassign_wizard': ('重新指派待辦', '改派'),
    'action_mail_activity_cancel_wizard': ('取消待辦', '取消'),
}
# 畫面上的按鈕、精靈標題：只換完整的屬性值，不碰句子裡的字
ARCH_TERMS = [('重新指派待辦', '改派'), ('重新指派', '改派'), ('取消待辦', '取消')]


def migrate(cr, version):
    for xmlid, (old, new) in ACTIONS.items():
        cr.execute("""
            UPDATE ir_act_window a
               SET name = jsonb_set(a.name, '{zh_TW}', to_jsonb(%s::text))
              FROM ir_model_data d
             WHERE d.module = 'dobtor_mail_activity' AND d.name = %s
               AND d.model = 'ir.actions.act_window' AND d.res_id = a.id
               AND a.name->>'zh_TW' = %s
        """, (new, xmlid, old))
    cr.execute("""
        SELECT v.id, v.arch_db->>'zh_TW'
          FROM ir_ui_view v
          JOIN ir_model_data d ON d.model = 'ir.ui.view' AND d.res_id = v.id
         WHERE d.module = 'dobtor_mail_activity' AND v.arch_db ? 'zh_TW'
    """)
    for view_id, arch in cr.fetchall():
        new_arch = arch
        for old, new in ARCH_TERMS:
            for attr in ('string', 'title', 'aria-label'):
                new_arch = new_arch.replace('%s="%s"' % (attr, old), '%s="%s"' % (attr, new))
        if new_arch != arch:
            cr.execute("UPDATE ir_ui_view SET arch_db = jsonb_set(arch_db, '{zh_TW}', to_jsonb(%s::text)) WHERE id = %s",
                       (new_arch, view_id))
