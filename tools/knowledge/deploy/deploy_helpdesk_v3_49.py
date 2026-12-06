"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：服務支援 v3 第 2、3 批（2026-12-06，決策 68）。

Helpdesk dev-18.0：
  dobtor_helpdesk 18.0.4.3.0：內部提報以系統訊息回覆提報人、提報人回覆自動恢復、「我提出的提報」「提出內部提報」選單、
                              客戶入口可以對自己的專案提報、內部提報不顯示客戶欄位
  dobtor_helpdesk_project 18.0.2.0.0（新模組；v1 同名模組在 admin 已解除安裝）：專案統計按鈕「未結提報 對外／對內」、
                              達成里程碑時提醒未結的對外提報（不阻擋）

  1. 確認：實例、議題核心模組列、無進行中作業
  2. 掃描 Helpdesk dev-18.0，確認目錄版本
  3. 下載 dobtor_helpdesk → 更新
  4. dobtor_helpdesk_project：沒有模組列就新增 → 下載 → 安裝
  5. 驗證：版本、登入頁
預設不備份（使用者 12/05 指示）。中途停止：修正後用 --from N 接著跑（重跑第 3 步以後也要掃描：--from 2）。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402
import deploy_helpdesk_v2_49 as v2  # noqa: E402
import deploy_helpdesk_scope_meeting_49 as tools  # noqa: E402

HELPDESK = v2.HELPDESK
CORE_ROW = 21827
NEW = 'dobtor_helpdesk_project'
VERSIONS = {
    'dobtor_helpdesk': '18.0.4.3.0',
    NEW: '18.0.2.0.0',
}

SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name", (NAMES,))
for name, state, ver in cr.fetchall():
    print("MODULE", name, state, ver)
'''.replace('NAMES,', repr(tuple(VERSIONS)) + ',')


def host():
    out = tools.subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                               input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=1)
    start = ap.parse_args().start

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    core = ro('infrastructure.instance_module', 'read', [CORE_ROW],
              fields=['technical_name', 'instance_id', 'op_state', 'current_revision', 'state'])[0]
    assert core['technical_name'] == 'dobtor_helpdesk' and core['instance_id'][0] == base.INSTANCE, core
    assert core['op_state'] not in ('queued', 'running'), f'有進行中作業，停止：{core}'
    print(f'  實例 49 {inst["display_name"]}；列 {CORE_ROW} dobtor_helpdesk {core["state"]} {core["current_revision"]}')
    host()

    if start <= 2:
        base.step(2, '掃描 Helpdesk 目錄')
        tools.scan(HELPDESK['branch'])
        for name, ver in VERSIONS.items():
            v = base.module_version_id(name, HELPDESK)
            assert v['version'] == ver, f'{name} 目錄版本 {v["version"]}，不是 {ver}，停止'
        print('  目錄版本正確')

    if start <= 3:
        base.step(3, '下載 dobtor_helpdesk → 更新')
        tools.download(CORE_ROW, 'dobtor_helpdesk', 3)
        rw('infrastructure.instance_module', 'action_direct_update', [CORE_ROW], unsafe=True)
        wait_rows([CORE_ROW], '更新 dobtor_helpdesk')
        out = host()
        tools.host_log_tail()
        if tools.module_state(out, 'dobtor_helpdesk') != ('installed', VERSIONS['dobtor_helpdesk']):
            raise SystemExit('★ dobtor_helpdesk 沒升到預期版本，先看上面 log；修正後 --from 3')
        print('  登入頁 200：', login_ok())

    if start <= 4:
        base.step(4, f'{NEW}：新增模組列（沒有才新增）→ 下載 → 安裝')
        row = tools.row_of(NEW)
        if row:
            print(f'  已有模組列 {row["id"]}（{row["state"]}）')
        else:
            vid = base.module_version_id(NEW, HELPDESK)['id']
            rid = rw('infrastructure.instance_module', 'create', [{
                'instance_id': base.INSTANCE, 'repository_id': HELPDESK['repo'], 'branch_id': HELPDESK['branch'],
                'module_id': vid, 'module_type': 'custom', 'install_mode': 'install',
            }], unsafe=True)
            rid = rid[0] if isinstance(rid, list) else rid
            print(f'  新增模組列 {rid}')
            row = tools.row_of(NEW)
        tools.download(row['id'], NEW, 4)
        out = host()
        if tools.module_state(out, NEW)[0] != 'installed':
            rw('infrastructure.instance_module', 'action_direct_install', [row['id']], unsafe=True)
            wait_rows([row['id']], f'安裝 {NEW}')

    base.step(5, '驗證')
    out = host()
    tools.host_log_tail()
    ok = all(tools.module_state(out, n) == ('installed', v) for n, v in VERSIONS.items())
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 已上線（重新整理後台即可）' if ok else '⚠ 有模組不在預期狀態，看上面 MODULE 行')


if __name__ == '__main__':
    main()
