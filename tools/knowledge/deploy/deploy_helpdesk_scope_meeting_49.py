"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：建立待辦精靈「歸屬類型」＋會議記錄帶入（2026-12-04）。

PT 241514b：dobtor_mail_activity 18.0.3.0.3、dobtor_mail_activity_project 18.0.1.2.1
  （目標文件只同步允許的模型＝修 admin「Wrong value for target_ref: project.project,2」；hide_project_field；activity_main）
Helpdesk 04d16c3＋後續（會議記錄客戶＝客戶公司）：dobtor_helpdesk 18.0.3.0.3（歸屬類型、專案由節點推算、服務欄位只在服務顯示）
                  dobtor_meeting_minutes_helpdesk 18.0.1.0.0（新模組，會議記錄的歸屬類型；控制台新增列後安裝）
主機版本 → HEAD 之間這些模組只有上述 commit（已確認：0e854e4／b2775e9／49c62bb）。

★ 順序不能反：議題核心的畫面用到生產力工具新加的 hide_project_field 與 activity_main，
  必須先更新 dobtor_mail_activity，再下載／更新議題核心。

  1. 確認：實例、模組列與主機版本、無進行中作業、磁碟 ≥ 5G、會議記錄已安裝
  2. 掃描 ProductivityTools 與 Helpdesk dev-18.0，確認目錄版本
  3. 先備份（以現有程式更新 dobtor_mail_activity，網站照常）；--skip-backup 可略過
  4. 下載 dobtor_mail_activity、dobtor_mail_activity_project → 更新 dobtor_mail_activity
  5. 下載 dobtor_helpdesk → 更新
  6. 新增 dobtor_meeting_minutes_helpdesk 模組列 → 下載 → 安裝
  7. 驗證：版本、歸屬類型中文、會議記錄的歸屬類型欄位、log、登入頁
中途停止：修正後用 --from N 接著跑（第 3 步之後重跑要掃描目錄：--from 2 --skip-backup）。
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

PT = base.PT                    # {'repo': 37, 'branch': 99}
HELPDESK = v2.HELPDESK          # {'repo': 763, 'branch': 222975}
MA_ROW, MAP_ROW, CORE_ROW, MM_ROW = 3955, 18486, 21827, 3958
EXPECT_ROWS = {
    MA_ROW: ('dobtor_mail_activity', '0e854e4'),
    MAP_ROW: ('dobtor_mail_activity_project', 'b2775e9'),
    CORE_ROW: ('dobtor_helpdesk', '49c62bb'),
}
VERSIONS = {
    'dobtor_mail_activity': ('pt', '18.0.3.0.3'),
    'dobtor_mail_activity_project': ('pt', '18.0.1.2.1'),
    'dobtor_helpdesk': ('hd', '18.0.3.0.3'),
    'dobtor_meeting_minutes_helpdesk': ('hd', '18.0.1.0.0'),
}
NEW = 'dobtor_meeting_minutes_helpdesk'

SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name", (NAMES,))
for name, state, ver in cr.fetchall():
    print("MODULE", name, state, ver)
cr.execute("""SELECT s.value, s.name->>'zh_TW' FROM ir_model_fields_selection s JOIN ir_model_fields f ON f.id = s.field_id
              WHERE f.model = 'mail.activity.create.wizard' AND f.name = 'helpdesk_scope_filter' ORDER BY s.sequence""")
print("FILTER_ZH", cr.fetchall())
cr.execute("""SELECT name FROM ir_model_fields WHERE model = 'note.note' AND name = 'helpdesk_scope'
              ORDER BY name""")
print("NOTE_FIELDS", [r[0] for r in cr.fetchall()])
'''.replace('NAMES,', repr(tuple(VERSIONS) + ('dobtor_meeting_minutes',)) + ',')


def ssh(cmd, timeout=180):
    out = subprocess.run(base.SSH + [cmd], capture_output=True, text=True, timeout=timeout)
    return (out.stdout + out.stderr).strip()


def host():
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                         input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def host_log_tail():
    cmd = ("tail -n 4000 /etc/odoo/odoo.log | grep -E 'update END|install END|Traceback|ParseError|invalid module|"
           "Some modules are not loaded' | grep -v license_session | tail -12")
    out = subprocess.run(base.SSH + ['docker', 'exec', base.CONTAINER, 'sh', '-c', cmd],
                         capture_output=True, text=True, timeout=120)
    print(out.stdout.strip())


def module_state(out, name):
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == 'MODULE' and parts[1] == name:
            return parts[2], (parts[3] if len(parts) > 3 else None)
    return None, None


def row_of(name):
    rows = ro('infrastructure.instance_module', 'search_read',
              [('instance_id', '=', base.INSTANCE), ('technical_name', '=', name)],
              fields=['id', 'state', 'op_state', 'repository_id'])
    return rows[0] if rows else None


def scan(branch_id):
    try:
        rw('github.repository.branch', 'action_scan_now', [branch_id], unsafe=True)
    except Exception as e:  # noqa: BLE001
        print('  掃描回報：', str(e)[:300])


def download(row_id, name, step):
    rw('infrastructure.instance_module', 'action_direct_download', [row_id], unsafe=True)
    if wait_rows([row_id], f'下載 {name}')[0]['op_state'] != 'done':
        raise SystemExit(f'★ {name} 下載失敗，停止；修正後 --from {step}')


def update(row_id, name, step):
    rw('infrastructure.instance_module', 'action_direct_update', [row_id], unsafe=True)
    wait_rows([row_id], f'更新 {name}')
    out = host()
    host_log_tail()
    if module_state(out, name) != ('installed', VERSIONS[name][1]):
        raise SystemExit(f'★ {name} 沒升到 {VERSIONS[name][1]}，先看上面 log；修正後 --from {step}')
    print('  登入頁 200：', login_ok())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=1)
    ap.add_argument('--skip-backup', action='store_true')
    start = ap.parse_args().start
    skip_backup = ap.parse_args().skip_backup

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    rows = ro('infrastructure.instance_module', 'read', list(EXPECT_ROWS) + [MM_ROW],
              fields=['technical_name', 'instance_id', 'op_state', 'current_revision', 'state'])
    for r in rows:
        assert r['instance_id'][0] == base.INSTANCE, r
        assert r['op_state'] not in ('queued', 'running'), f'有進行中作業，停止：{r}'
        if r['id'] in EXPECT_ROWS:
            name, rev = EXPECT_ROWS[r['id']]
            assert r['technical_name'] == name, r
            if start == 1 and r['current_revision'] != rev:
                print(f'  ⚠ 列 {r["id"]} {name} 主機版本 {r["current_revision"]}（預期 {rev}）')
        print(f'  列 {r["id"]} {r["technical_name"]} {r["state"]} {r["current_revision"]}')
    assert any(r['technical_name'] == 'dobtor_meeting_minutes' and r['state'] == 'installed' for r in rows), \
        '會議記錄沒有安裝，停止'
    df = ssh("df -BG / | tail -1 | awk '{print $4}'")
    print(f'  實例 49 {inst["display_name"]}；磁碟剩 {df}')
    if not skip_backup and start <= 3:
        assert int(df.rstrip('G') or 0) >= 5, '磁碟不足 5G，先清舊備份（或 --skip-backup）'
    host()

    if start <= 2:
        base.step(2, '掃描目錄')
        scan(PT['branch'])
        scan(HELPDESK['branch'])
        for name, (repo, ver) in VERSIONS.items():
            v = base.module_version_id(name, PT if repo == 'pt' else HELPDESK)
            assert v['version'] == ver, f'{name} 目錄版本 {v["version"]}，不是 {ver}，停止'
        print('  目錄版本正確')

    if start <= 3 and not skip_backup:
        base.step(3, '先備份（以現有程式更新 dobtor_mail_activity，網站照常）')
        rw('infrastructure.instance_module', 'action_direct_update', [MA_ROW],
           unsafe=True, context={'pre_update_backup': True})
        if wait_rows([MA_ROW], '更新（含備份）')[0]['op_state'] != 'done':
            raise SystemExit('備份沒有完成，停止（還沒動到任何程式）')

    if start <= 4:
        base.step(4, '下載 dobtor_mail_activity、dobtor_mail_activity_project → 更新')
        download(MA_ROW, 'dobtor_mail_activity', 4)
        download(MAP_ROW, 'dobtor_mail_activity_project', 4)
        out = update(MA_ROW, 'dobtor_mail_activity', 4)
        if module_state(out, 'dobtor_mail_activity_project') != ('installed', VERSIONS['dobtor_mail_activity_project'][1]):
            update(MAP_ROW, 'dobtor_mail_activity_project', 4)

    if start <= 5:
        base.step(5, '下載 dobtor_helpdesk → 更新（期間後台建立待辦可能短暫異常）')
        download(CORE_ROW, 'dobtor_helpdesk', 5)
        update(CORE_ROW, 'dobtor_helpdesk', 5)

    if start <= 6:
        base.step(6, f'新增 {NEW} 模組列 → 下載 → 安裝')
        row = row_of(NEW)
        if row:
            print(f'  已有模組列 {row["id"]}')
        else:
            vid = base.module_version_id(NEW, HELPDESK)['id']
            rid = rw('infrastructure.instance_module', 'create', [{
                'instance_id': base.INSTANCE, 'repository_id': HELPDESK['repo'], 'branch_id': HELPDESK['branch'],
                'module_id': vid, 'module_type': 'custom', 'install_mode': 'install',
            }], unsafe=True)
            rid = rid[0] if isinstance(rid, list) else rid
            print(f'  新增模組列 {rid}')
            row = row_of(NEW)
        download(row['id'], NEW, 6)
        out = host()
        if module_state(out, NEW)[0] != 'installed':
            rw('infrastructure.instance_module', 'action_direct_install', [row['id']], unsafe=True)
            wait_rows([row['id']], f'安裝 {NEW}')

    base.step(7, '驗證')
    out = host()
    host_log_tail()
    ok = all(module_state(out, n) == ('installed', v) for n, (_r, v) in VERSIONS.items()) \
        and "'服務'" in out and 'helpdesk_scope' in out.split('NOTE_FIELDS', 1)[-1]
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 已上線（使用者重新整理後台即可使用）' if ok else '⚠ 有項目不在預期狀態，看上面輸出')
    print('  ★ 控制台列狀態若停在 uninstalled（auto_install 連帶安裝），請手動對齊為 installed')


if __name__ == '__main__':
    main()
