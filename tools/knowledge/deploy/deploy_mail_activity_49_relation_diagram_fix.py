"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：dobtor_mail_activity 關聯圖 res_id 修正（PT f031c89，2026-12-04）。

主機版本 da25b09 → HEAD 之間 dobtor_mail_activity 只有這一個 JS 檔變更（已確認）；
只改前端 JS，不需更新模組：下載會重啟服務，前端資源於下次載入時重建。

  1. 確認：實例名稱、列 3955＝dobtor_mail_activity、無進行中作業
  2. 下載 dobtor_mail_activity（重啟服務，約 30 秒）
  3. 驗證：主機檔案含 _resId、登入頁 200
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402

ROW = 3955
FILE = ('/opt/odoo/env00000115/Prod_admin/sources/Dobtor/ProductivityTools/dobtor_mail_activity/'
        'static/src/views/fields/relation_diagram/relation_diagram_field.js')


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    row = ro('infrastructure.instance_module', 'read', [ROW],
             fields=['technical_name', 'instance_id', 'op_state', 'current_revision'])[0]
    assert row['technical_name'] == 'dobtor_mail_activity' and row['instance_id'][0] == base.INSTANCE, row
    assert row['op_state'] not in ('queued', 'running'), row
    print(f'  實例 49 {inst["display_name"]}；列 {ROW} 目前版本 {row["current_revision"]}')

    base.step(2, '下載 dobtor_mail_activity（重啟服務）')
    rw('infrastructure.instance_module', 'action_direct_download', [ROW], unsafe=True)
    if wait_rows([ROW], '下載')[0]['op_state'] != 'done':
        raise SystemExit('下載失敗，停止（主機仍是原本的程式）')

    base.step(3, '驗證')
    out = subprocess.run(base.SSH + [f'grep -c "_resId" {FILE}'], capture_output=True, text=True, timeout=60)
    count = (out.stdout or '0').strip()
    print('  主機檔案 _resId 出現次數：', count)
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 關聯圖修正已上線（使用者重新整理後台即生效）' if count not in ('', '0') else '⚠ 主機檔案沒有修正')


if __name__ == '__main__':
    main()
