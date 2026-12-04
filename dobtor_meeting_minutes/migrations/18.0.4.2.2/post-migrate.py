# -*- coding: utf-8 -*-
"""App 選單「個人筆記」改名「會議記錄」。

選單名稱是可翻譯欄位：資料檔只更新 en_US，既有的 zh_TW 等譯文不會被 .po 覆蓋，
畫面會繼續顯示「個人筆記」。這裡清掉非 en_US 的舊譯文，升級結束載入翻譯時再由 .po 補上。
"""


def migrate(cr, version):
    cr.execute("""
        UPDATE ir_ui_menu m
           SET name = jsonb_build_object('en_US', m.name->>'en_US')
          FROM ir_model_data d
         WHERE d.model = 'ir.ui.menu' AND d.res_id = m.id
           AND d.module = 'dobtor_meeting_minutes' AND d.name = 'menu_notebook_root'
    """)
