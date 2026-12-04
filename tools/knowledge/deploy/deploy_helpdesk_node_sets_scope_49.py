"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：議題核心 18.0.3.0.4——心智圖點節點，歸屬類型徽章自動切換（2026-12-05）。

Helpdesk 831326b；主機 d199f95 → HEAD 之間 dobtor_helpdesk 只有這一個 commit（已確認）。
只改前端 JS ＋ 版號，沒有結構變更 → 不做更新前備份。

  1. 確認：實例名稱、列 21827＝dobtor_helpdesk、主機核心 18.0.3.0.3、無進行中作業
  2. 掃描 Helpdesk dev-18.0，目錄核心版本 18.0.3.0.4
  3. 下載核心 → 更新（約 3 分鐘，期間網站可能短暫 502）
  4. 驗證：版本、主機 JS 已含新程式、登入頁 200
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402
import deploy_helpdesk_v2_49 as v2  # noqa: E402

CORE_ROW = 21827
FROM_VERSION = '18.0.3.0.3'
VERSION = '18.0.3.0.4'
JS = ('/opt/odoo/env00000115/Prod_admin/sources/Dobtor/Helpdesk/dobtor_helpdesk/'
      'static/src/js/helpdesk_scope_diagram.js')
CHECK = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT state, latest_version FROM ir_module_module WHERE name='dobtor_helpdesk'"); print("CORE", cr.fetchone())
'''


def check():
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                         input=CHECK, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    row = ro('infrastructure.instance_module', 'read', [CORE_ROW],
             fields=['technical_name', 'instance_id', 'op_state', 'current_revision'])[0]
    assert row['technical_name'] == 'dobtor_helpdesk' and row['instance_id'][0] == base.INSTANCE, row
    assert row['op_state'] not in ('queued', 'running'), f'列 {CORE_ROW} 有進行中作業，停止：{row}'
    print(f'  實例 49 {inst["display_name"]}；列 {CORE_ROW} dobtor_helpdesk（主機 {row["current_revision"]}）')
    out = check()
    assert f"('installed', '{FROM_VERSION}')" in out or f"('installed', '{VERSION}')" in out, '核心版本不符，停止'

    base.step(2, '掃描目錄')
    rw('github.repository.branch', 'action_scan_now', [v2.HELPDESK['branch']], unsafe=True)
    v = base.module_version_id('dobtor_helpdesk', v2.HELPDESK)
    assert v['version'] == VERSION, f'目錄版本 {v["version"]}，不是 {VERSION}，停止'

    base.step(3, '下載核心 → 更新')
    rw('infrastructure.instance_module', 'action_direct_download', [CORE_ROW], unsafe=True)
    if wait_rows([CORE_ROW], '下載')[0]['op_state'] != 'done':
        raise SystemExit('下載失敗，停止（主機仍跑原本的程式）')
    rw('infrastructure.instance_module', 'action_direct_update', [CORE_ROW], unsafe=True)
    wait_rows([CORE_ROW], '更新')

    base.step(4, '驗證')
    out = check()
    v2.host_log_tail()
    js = subprocess.run(base.SSH + [f'grep -c "helpdesk_scope_filter: data.scope" {JS}'],
                        capture_output=True, text=True, timeout=60).stdout.strip()
    ok = f"'{VERSION}')" in out and js not in ('', '0')
    print('  主機 JS 已含新程式：', js not in ('', '0'))
    print('  登入頁 200：', login_ok())
    print('\n結果：', f'✅ {VERSION} 已上線（重新整理後台即可）' if ok else '⚠ 看上面輸出')


if __name__ == '__main__':
    main()
