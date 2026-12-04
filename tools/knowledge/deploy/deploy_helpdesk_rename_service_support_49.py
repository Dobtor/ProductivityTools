"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：議題核心 18.0.3.0.2——「議題追蹤」改名「服務支援」（2026-12-04）。

Helpdesk 713a837＋後續國定假日排程前綴修正；主機 9f0ca78 → HEAD 之間 dobtor_helpdesk 只有這兩個 commit（已確認）。
只改中文名稱（po）＋ post-migrate 改既有紀錄的中文，沒有結構變更 → 不做更新前備份。

  1. 確認：實例名稱、列 21827＝dobtor_helpdesk、主機核心 18.0.3.0.1、無進行中作業
  2. 掃描 Helpdesk dev-18.0，目錄核心版本 18.0.3.0.2
  3. 下載核心 → 更新（約 3–5 分鐘，期間網站可能短暫 502）
  4. 驗證：版本、選單／分類／團隊／排程中文名稱、登入頁 200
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
FROM_VERSION = '18.0.3.0.1'
VERSION = '18.0.3.0.2'
CHECK = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT state, latest_version FROM ir_module_module WHERE name='dobtor_helpdesk'"); print("CORE", cr.fetchone())
cr.execute("""SELECT d.name, m.name->>'zh_TW' FROM ir_ui_menu m JOIN ir_model_data d ON d.res_id=m.id AND d.model='ir.ui.menu'
              WHERE d.module='dobtor_helpdesk' AND d.name='menu_helpdesk_root'"""); print("MENU", cr.fetchall())
cr.execute("""SELECT d.name, c.name->>'zh_TW' FROM ir_module_category c JOIN ir_model_data d ON d.res_id=c.id AND d.model='ir.module.category'
              WHERE d.module='dobtor_helpdesk'"""); print("CATEGORY", cr.fetchall())
cr.execute("""SELECT m.name->>'zh_TW' FROM ir_model m WHERE m.model='dobtor.helpdesk.team'"""); print("TEAM", cr.fetchall())
cr.execute("""SELECT a.name->>'zh_TW' FROM ir_cron c JOIN ir_act_server a ON a.id=c.ir_actions_server_id
              JOIN ir_model_data d ON d.res_id=c.id AND d.model='ir.cron' WHERE d.module='dobtor_helpdesk'"""); print("CRONS", cr.fetchall())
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
             fields=['technical_name', 'instance_id', 'op_state'])[0]
    assert row['technical_name'] == 'dobtor_helpdesk' and row['instance_id'][0] == base.INSTANCE, row
    assert row['op_state'] not in ('queued', 'running'), f'列 {CORE_ROW} 有進行中作業，停止：{row}'
    print(f'  實例 49 {inst["display_name"]}；列 {CORE_ROW} dobtor_helpdesk')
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
    ok = f"'{VERSION}')" in out and '議題追蹤' not in out and '客服：' not in out and "MENU [('menu_helpdesk_root', '服務支援')]" in out
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 18.0.3.0.2 已上線，選單已改為「服務支援」（重新整理後台即可看到）' if ok else '⚠ 看上面輸出')


if __name__ == '__main__':
    main()
