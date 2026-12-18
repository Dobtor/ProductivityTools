"""18.0.4.11.0：會議記錄內容開放給建立者與行事曆參與者編輯，「可見範圍」的說明跟著改。

升級載入翻譯不覆寫既有中文，欄位說明會留著舊的「只有建立者可以編輯」；只改仍是舊文字的。
"""
NEW = ('除擁有者外，誰可以檢視這份會議記錄。\n- 邀請對象可見：關聯行事曆活動的與會者與必要簽署人。\n'
       '- 全面公開：所有內部使用者。\n不論此設定為何，擁有者、建立者和關聯行事曆的參與者都可以編輯內容。')


def migrate(cr, version):
    cr.execute("""
        UPDATE ir_model_fields SET help = jsonb_set(help, '{zh_TW}', to_jsonb(%s::text))
         WHERE model = 'note.note' AND name = 'meeting_visibility'
           AND help ? 'zh_TW' AND help->>'zh_TW' LIKE %s
    """, (NEW, '%只有建立者可以編輯%'))
