"""實例 49（admin.dobtor.com）：議題核心 18.0.3.0.1——清除 v1 殘留記錄、重建等候排程（2026-12-04）。

  1. 確認目標、主機核心是 18.0.3.0.0
  2. 掃描 Helpdesk dev-18.0，目錄核心版本 18.0.3.0.1
  3. 下載核心 → 立刻更新（約 3–5 分鐘，期間後台可能短暫異常）
  4. 驗證：版本、舊規則 0、三個排程都在、登入頁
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
VERSION = '18.0.3.0.1'
CHECK = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT state, latest_version FROM ir_module_module WHERE name='dobtor_helpdesk'"); print("CORE", cr.fetchone())
cr.execute("SELECT count(*) FROM ir_rule WHERE domain_force ILIKE '%%helpdesk_ticket%%'"); print("STALE_RULES", cr.fetchone()[0])
cr.execute("SELECT c.cron_name, c.active FROM ir_cron c JOIN ir_model_data d ON d.res_id=c.id AND d.model='ir.cron' WHERE d.module='dobtor_helpdesk'"); print("CRONS", cr.fetchall())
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
    row = ro('infrastructure.instance_module', 'read', [CORE_ROW], fields=['technical_name', 'instance_id', 'op_state'])[0]
    assert row['technical_name'] == 'dobtor_helpdesk' and row['instance_id'][0] == base.INSTANCE, row
    out = check()
    assert "('installed', '18.0.3.0.0')" in out or "('installed', '%s')" % VERSION in out, '核心不是 v2，停止'

    base.step(2, '掃描目錄')
    rw('github.repository.branch', 'action_scan_now', [v2.HELPDESK['branch']], unsafe=True)
    v = base.module_version_id('dobtor_helpdesk', v2.HELPDESK)
    assert v['version'] == VERSION, v

    base.step(3, '下載核心 → 更新')
    rw('infrastructure.instance_module', 'action_direct_download', [CORE_ROW], unsafe=True)
    if wait_rows([CORE_ROW], '下載')[0]['op_state'] != 'done':
        raise SystemExit('下載失敗，停止（主機仍跑 18.0.3.0.0 程式）')
    rw('infrastructure.instance_module', 'action_direct_update', [CORE_ROW], unsafe=True)
    wait_rows([CORE_ROW], '更新')

    base.step(4, '驗證')
    out = check()
    v2.host_log_tail()
    ok = "'%s')" % VERSION in out and 'STALE_RULES 0' in out and 'waiting rules' in out
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 18.0.3.0.1 已上線、舊規則已清、等候排程已重建' if ok else '⚠ 看上面輸出')


if __name__ == '__main__':
    main()
