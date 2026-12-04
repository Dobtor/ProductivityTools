"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：待辦精靈完成後不整頁重新載入（2026-12-04）。

PT 0e854e4（dobtor_mail_activity 12 檔）＋ Helpdesk 9f0ca78（dobtor_helpdesk 1 檔）。
主機版本 → HEAD 之間兩個模組都只有這次的 commit（已確認：f031c89..0e854e4、3c82d81..9f0ca78）。
只改 Python 回傳值與前端 JS，沒有欄位／視圖／資料變更：下載（重啟服務）即可，不更新模組。

  1. 確認：實例名稱、列 3955＝dobtor_mail_activity、列 21827＝dobtor_helpdesk、無進行中作業
  2. 下載 dobtor_mail_activity（重啟服務）
  3. 下載 dobtor_helpdesk（重啟服務）
  4. 驗證：主機檔案已是 act_window_close、登入頁 200
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402

ROWS = [(3955, 'dobtor_mail_activity'), (21827, 'dobtor_helpdesk')]
SRC = '/opt/odoo/env00000115/Prod_admin/sources/Dobtor'
DONE_WIZARD = f'{SRC}/ProductivityTools/dobtor_mail_activity/wizards/mail_activity_done_wizard.py'
HD_ACTIVITY = f'{SRC}/Helpdesk/dobtor_helpdesk/models/mail_activity.py'


def host(cmd):
    out = subprocess.run(base.SSH + [cmd], capture_output=True, text=True, timeout=60)
    return (out.stdout or '').strip()


def main():
    start = int(sys.argv[sys.argv.index('--from') + 1]) if '--from' in sys.argv else 1
    only = int(sys.argv[sys.argv.index('--only') + 1]) if '--only' in sys.argv else None  # 只跑這一個下載步驟

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    for row_id, name in ROWS:
        row = ro('infrastructure.instance_module', 'read', [row_id],
                 fields=['technical_name', 'instance_id', 'op_state', 'current_revision'])[0]
        assert row['technical_name'] == name and row['instance_id'][0] == base.INSTANCE, row
        assert row['op_state'] not in ('queued', 'running'), row
        print(f'  列 {row_id} {name} 目前版本 {row["current_revision"]}')
    print(f'  實例 49 {inst["display_name"]}')

    for n, (row_id, name) in enumerate(ROWS, start=2):
        if start > n or (only is not None and only != n):
            continue
        base.step(n, f'下載 {name}（重啟服務）')
        rw('infrastructure.instance_module', 'action_direct_download', [row_id], unsafe=True)
        if wait_rows([row_id], '下載')[0]['op_state'] != 'done':
            raise SystemExit(f'{name} 下載失敗，停止（修正後用 --from {n} 接著跑）')

    base.step(4, '驗證')
    # 舊版其他方法本來就有 act_window_close，要用這次才有的註解判斷
    done_ok = host(f'grep -c "只關精靈" {DONE_WIZARD}') not in ('', '0')
    done_reload = host(f"grep -c \"'tag': 'reload'\" {DONE_WIZARD}")
    hd_ok = host(f'grep -c "不整頁重新載入" {HD_ACTIVITY}') not in ('', '0')
    print('  完成精靈已是新程式（只關精靈）：', done_ok, '（殘留 reload：', done_reload or '0', '）')
    print('  議題核心復原按鈕已更新：', hd_ok)
    print('  登入頁 200：', login_ok())
    ok = done_ok and hd_ok and done_reload in ('', '0')
    print('\n結果：', '✅ 已上線（使用者重新整理後台即生效）' if ok else '⚠ 看上面輸出')


if __name__ == '__main__':
    main()
