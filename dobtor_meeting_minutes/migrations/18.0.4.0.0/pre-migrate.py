# -*- coding: utf-8 -*-
"""18.0.4.0.0 — 會議摘要收回核心；舊 bridge dobtor_ai_chatbot_meeting_minutes 程式碼已刪除。

18.0.2.0.0 曾把摘要相關記錄的 ir_model_data 歸屬改到 bridge；這裡反向收回，
讓核心以「相同 xmlid」就地接手，資料（摘要內容、範本、歷史紀錄）全部保留。

步驟（只在資料庫裡有舊 bridge 留下的 ir_model_data 時才做事；冪等）：

1. ★ 先刪掉舊 bridge 的所有視圖（含 QWeb 報表樣板）。它們引用
   `meeting_summary_chatbot_id`，而那個欄位已沒有程式碼；留著的話，核心載入
   自己的設定頁／公司表單時，Odoo 會把所有繼承視圖合併後驗證 → ParseError，
   整個升級失敗。核心會用同名 xmlid 重新建立需要的視圖。
2. 其餘 xmlid（模型、欄位、範本資料、選單、動作、權限、規則）改歸核心。
   核心沒有重新定義的（例：`note.summary.log.chatbot_id`、
   `res.company.meeting_summary_chatbot_id`）會在本次升級結束時被核心的
   孤兒清理移除並刪欄 —— 那正是要的：它們指向已廢棄的 ai.chatbot。
   ★ 例外：`chatbot_meeting_summary`（一筆 ai.chatbot 記錄）留在舊模組名下，
   不讓核心的孤兒清理去刪別的模組的資料。
3. 舊 bridge 標成未安裝。

★ 前提：舊 bridge 的程式碼必須已經不在 addons path。它還在、又是安裝狀態的話，
  它會在本次升級中被一併載入、用自己的 xmlid 重建一份視圖與選單（重複的摘要分頁）。
  所以這種情況直接中止並說明，不要升級到一半才發現。
"""
import logging

from odoo.modules.module import get_module_path

_logger = logging.getLogger(__name__)

CORE = 'dobtor_meeting_minutes'
OLD = 'dobtor_ai_chatbot_meeting_minutes'
KEEP_UNDER_OLD = ('chatbot_meeting_summary',)


def _view_ids(cr):
    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = %s AND model = 'ir.ui.view'
    """, (OLD,))
    return [row[0] for row in cr.fetchall()]


def _delete_views(cr, view_ids):
    """刪掉舊 bridge 的視圖；先刪子視圖（inherit_id 是 ondelete=restrict）。"""
    if not view_ids:
        return 0
    cr.execute("""
        WITH RECURSIVE tree AS (
            SELECT id, 0 AS depth FROM ir_ui_view WHERE id = ANY(%s)
            UNION
            SELECT v.id, t.depth + 1 FROM ir_ui_view v JOIN tree t ON v.inherit_id = t.id
        )
        SELECT id, max(depth) FROM tree GROUP BY id ORDER BY max(depth) DESC
    """, (view_ids,))
    ordered = [row[0] for row in cr.fetchall()]
    outside = set(ordered) - set(view_ids)
    if outside:
        # 別的模組繼承了舊 bridge 的視圖：不替別人刪，說清楚讓人處理
        raise RuntimeError(
            '%s 的視圖被其他模組繼承（ir_ui_view id：%s），請先處理那些模組再升級 %s。'
            % (OLD, sorted(outside), CORE))
    for view_id in ordered:
        cr.execute('DELETE FROM ir_ui_view WHERE id = %s', (view_id,))
    cr.execute("""
        DELETE FROM ir_model_data WHERE module = %s AND model = 'ir.ui.view'
    """, (OLD,))
    return len(ordered)


def migrate(cr, version):
    if not version:
        return

    cr.execute("SELECT state FROM ir_module_module WHERE name = %s", (OLD,))
    row = cr.fetchone()
    old_state = row[0] if row else None
    if old_state in ('installed', 'to upgrade', 'to remove') and get_module_path(OLD, display_warning=False):
        raise RuntimeError(
            '%(old)s 已由 %(core)s 18.0.4.0.0 取代，但它的程式碼還在 addons path 且為安裝狀態。'
            '請先更新 AI repo（該模組已刪除）或把它從 addons path 移除，再升級 %(core)s。'
            % {'old': OLD, 'core': CORE})

    cr.execute("SELECT count(*) FROM ir_model_data WHERE module = %s", (OLD,))
    if not cr.fetchone()[0]:
        return

    deleted = _delete_views(cr, _view_ids(cr))
    # ★ 兩邊都擴充的模型（note.note、res.company…）各有一筆同名的 ir.model xmlid、
    #   指向同一筆 ir.model；核心已經有了，舊的那筆直接刪，否則下面搬家撞唯一鍵。
    cr.execute("""
        DELETE FROM ir_model_data o
         USING ir_model_data c
         WHERE o.module = %s AND c.module = %s AND c.name = o.name
    """, (OLD, CORE))
    cr.execute("""
        UPDATE ir_model_data SET module = %s
         WHERE module = %s AND name NOT IN %s
    """, (CORE, OLD, KEEP_UNDER_OLD))
    moved = cr.rowcount
    cr.execute("""
        UPDATE ir_module_module SET state = 'uninstalled', latest_version = NULL
         WHERE name = %s AND state <> 'uninstalled'
    """, (OLD,))
    _logger.info('%s: took over %d xmlids from %s, removed %d legacy views',
                 CORE, moved, OLD, deleted)
