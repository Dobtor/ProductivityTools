"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：待辦隱藏專案／商機欄位＋不顯示相關資訊（2026-12-05）。

PT c4eca08：dobtor_mail_activity_project 18.0.1.3.0（公司開關 dobtor_activity_hide_project_fields）、
            dobtor_mail_activity_crm 18.0.1.2.1（商機欄位依開關隱藏）
Helpdesk 1da0fcd＋e5bc537（設計文件）＋18.0.3.0.6：dobtor_helpdesk 18.0.3.0.6
  （18.0.3.0.5：不顯示相關資訊、end-migrate 打開公司開關；18.0.3.0.6：修改歸屬精靈打不開）
主機版本 → HEAD 之間只有上述 commit（已確認：241514b／b2775e9／831326b）。

★ 順序：先更新 PT 兩個模組（資料表才有開關欄位），再更新議題核心（end-migrate 才打得開開關）。
只加一個公司欄位與畫面屬性，預設不備份（--backup 可先做更新前備份）。

  1. 確認：實例、三個模組列、無進行中作業
  2. 掃描 ProductivityTools 與 Helpdesk，確認目錄版本
  3. （--backup）以現有程式更新 dobtor_mail_activity，做更新前備份
  4. 下載 _project、_crm → 更新 _project（_crm 相依它，一起升級）
  5. 下載 dobtor_helpdesk → 更新
  6. 驗證：版本、公司開關已打開、登入頁
中途停止：修正後用 --from N 接著跑。
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402
import deploy_helpdesk_v2_49 as v2  # noqa: E402

PT = base.PT
HELPDESK = v2.HELPDESK
MA_ROW, MAP_ROW, MAC_ROW, CORE_ROW = 3955, 18486, 18469, 21827
ROWS = {MAP_ROW: 'dobtor_mail_activity_project', MAC_ROW: 'dobtor_mail_activity_crm', CORE_ROW: 'dobtor_helpdesk'}
VERSIONS = {
    'dobtor_mail_activity_project': ('pt', '18.0.1.3.0'),
    'dobtor_mail_activity_crm': ('pt', '18.0.1.2.1'),
    'dobtor_helpdesk': ('hd', '18.0.3.0.6'),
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
cr.execute("""SELECT 1 FROM information_schema.columns WHERE table_name = 'res_company'
              AND column_name = 'dobtor_activity_hide_project_fields'""")
if cr.fetchone():
    cr.execute("SELECT id, dobtor_activity_hide_project_fields FROM res_company ORDER BY id")
    print("HIDE_FLAG", cr.fetchall())
else:
    print("HIDE_FLAG none")
'''.replace('NAMES,', repr(tuple(VERSIONS)) + ',')


def host():
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                         input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def module_state(out, name):
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == 'MODULE' and parts[1] == name:
            return parts[2], (parts[3] if len(parts) > 3 else None)
    return None, None


def scan(branch_id):
    try:
        rw('github.repository.branch', 'action_scan_now', [branch_id], unsafe=True)
    except Exception as e:  # noqa: BLE001
        print('  掃描回報：', str(e)[:300])


def download(row_id, name, step):
    rw('infrastructure.instance_module', 'action_direct_download', [row_id], unsafe=True)
    if wait_rows([row_id], f'下載 {name}')[0]['op_state'] != 'done':
        raise SystemExit(f'★ {name} 下載失敗，停止；修正後 --from {step}')


def update(row_id, name, step, also=()):
    rw('infrastructure.instance_module', 'action_direct_update', [row_id], unsafe=True)
    wait_rows([row_id], f'更新 {name}')
    out = host()
    v2.host_log_tail()
    for n in (name,) + tuple(also):
        if module_state(out, n) != ('installed', VERSIONS[n][1]):
            raise SystemExit(f'★ {n} 沒升到 {VERSIONS[n][1]}，先看上面 log；修正後 --from {step}')
    print('  登入頁 200：', login_ok())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=1)
    ap.add_argument('--backup', action='store_true')
    args = ap.parse_args()
    start = args.start

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    for r in ro('infrastructure.instance_module', 'read', list(ROWS) + [MA_ROW],
                fields=['technical_name', 'instance_id', 'op_state', 'current_revision']):
        assert r['instance_id'][0] == base.INSTANCE, r
        assert r['id'] not in ROWS or r['technical_name'] == ROWS[r['id']], r
        assert r['op_state'] not in ('queued', 'running'), f'有進行中作業，停止：{r}'
        print(f'  列 {r["id"]} {r["technical_name"]} {r["current_revision"]}')
    print(f'  實例 49 {inst["display_name"]}')
    host()

    if start <= 2:
        base.step(2, '掃描目錄')
        scan(PT['branch'])
        scan(HELPDESK['branch'])
        for name, (repo, ver) in VERSIONS.items():
            v = base.module_version_id(name, PT if repo == 'pt' else HELPDESK)
            assert v['version'] == ver, f'{name} 目錄版本 {v["version"]}，不是 {ver}，停止'
        print('  目錄版本正確')

    if start <= 3 and args.backup:
        base.step(3, '先備份（以現有程式更新 dobtor_mail_activity，網站照常）')
        rw('infrastructure.instance_module', 'action_direct_update', [MA_ROW],
           unsafe=True, context={'pre_update_backup': True})
        if wait_rows([MA_ROW], '更新（含備份）')[0]['op_state'] != 'done':
            raise SystemExit('備份沒有完成，停止（還沒動到任何程式）')

    if start <= 4:
        base.step(4, '下載 _project、_crm → 更新 _project（_crm 一起升級）')
        download(MAP_ROW, 'dobtor_mail_activity_project', 4)
        download(MAC_ROW, 'dobtor_mail_activity_crm', 4)
        try:
            update(MAP_ROW, 'dobtor_mail_activity_project', 4, also=('dobtor_mail_activity_crm',))
        except SystemExit as e:
            if 'dobtor_mail_activity_crm' not in str(e):
                raise
            update(MAC_ROW, 'dobtor_mail_activity_crm', 4)

    if start <= 5:
        base.step(5, '下載 dobtor_helpdesk → 更新（end-migrate 打開公司開關；修改歸屬精靈）')
        download(CORE_ROW, 'dobtor_helpdesk', 5)
        update(CORE_ROW, 'dobtor_helpdesk', 5)

    base.step(6, '驗證')
    out = host()
    flag_line = next((l for l in out.splitlines() if l.startswith('HIDE_FLAG')), '')
    ok = all(module_state(out, n) == ('installed', v) for n, (_r, v) in VERSIONS.items()) \
        and 'True' in flag_line and 'False' not in flag_line
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 已上線（重新整理後台即可）' if ok else '⚠ 看上面輸出（HIDE_FLAG 應全為 True）')


if __name__ == '__main__':
    main()
