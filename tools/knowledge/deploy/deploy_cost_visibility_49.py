"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：部署 b2775e9 工時成本金額權限（2026-12-02）。

dobtor_mail_activity_project、dobtor_mail_activity_crm 18.0.1.1.0 → 18.0.1.2.0（新群組、畫面權限、搬工時保留原成本）。
  1. 確認目標與主機版本（新快照）
  2. 掃描 ProductivityTools dev-18.0（分支 99）、確認目錄版本
  3. 以現有程式跑一次含備份的更新（網站不受影響）
  4. 下載兩個模組 → 立刻更新專案橋接（-u 會連帶 CRM 橋接）；版本沒跟上再更新 CRM
  5. 驗證：版本、新群組存在、登入頁
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402

ROWS = {'dobtor_mail_activity_project': 18486, 'dobtor_mail_activity_crm': 18469}
OLD, NEW = '18.0.1.1.0', '18.0.1.2.0'
SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN ('dobtor_mail_activity_project','dobtor_mail_activity_crm') ORDER BY name")
for r in cr.fetchall(): print("MODULE", *r)
cr.execute("SELECT count(*) FROM ir_model_data WHERE module='dobtor_mail_activity_project' AND name='group_timesheet_cost_viewer'")
print("GROUP", cr.fetchone()[0])
cr.execute("SELECT count(*) FROM ir_cron WHERE active"); print("ACTIVE_CRONS", cr.fetchone()[0])
'''


def host():
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                         input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    for name, rid in ROWS.items():
        r = ro('infrastructure.instance_module', 'read', [rid], fields=['technical_name', 'instance_id', 'state', 'op_state'])[0]
        assert r['technical_name'] == name and r['instance_id'][0] == base.INSTANCE and r['state'] == 'installed', r
        assert r['op_state'] not in ('queued', 'running'), r
    out = host()
    for name in ROWS:
        assert f'MODULE {name} installed {OLD}' in out, f'{name} 主機版本不是 {OLD}'

    base.step(2, '掃描模組目錄')
    rw('github.repository.branch', 'action_scan_now', [base.PT['branch']], unsafe=True)
    for name in ROWS:
        assert base.module_version_id(name, base.PT)['version'] == NEW, name

    base.step(3, '先備份（以現有程式更新，網站不受影響）')
    rw('infrastructure.instance_module', 'action_direct_update', [ROWS['dobtor_mail_activity_project']],
       unsafe=True, context={'pre_update_backup': True})
    if wait_rows([ROWS['dobtor_mail_activity_project']], '更新（含備份）')[0]['op_state'] != 'done':
        raise SystemExit('備份沒有完成，停止')

    base.step(4, '下載 → 更新')
    for name, rid in ROWS.items():
        rw('infrastructure.instance_module', 'action_direct_download', [rid], unsafe=True)
        if wait_rows([rid], f'下載 {name}')[0]['op_state'] != 'done':
            raise SystemExit(f'{name} 下載失敗')
    rw('infrastructure.instance_module', 'action_direct_update', [ROWS['dobtor_mail_activity_project']], unsafe=True)
    wait_rows([ROWS['dobtor_mail_activity_project']], '更新 dobtor_mail_activity_project')
    out = host()
    if f'MODULE dobtor_mail_activity_crm installed {NEW}' not in out:
        rw('infrastructure.instance_module', 'action_direct_update', [ROWS['dobtor_mail_activity_crm']], unsafe=True)
        wait_rows([ROWS['dobtor_mail_activity_crm']], '更新 dobtor_mail_activity_crm')

    base.step(5, '驗證')
    out = host()
    ok = all(f'MODULE {n} installed {NEW}' in out for n in ROWS) and 'GROUP 1' in out
    print('  登入頁 200：', login_ok())
    print('\n結果：', f'✅ 兩個模組都到 {NEW}、群組已建立' if ok else '⚠ 不符預期')


if __name__ == '__main__':
    main()
