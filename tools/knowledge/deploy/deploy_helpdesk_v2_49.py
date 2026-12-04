"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：議題追蹤 v1 → v2（2026-12-04）。

前檢（唯讀已確認）：v1 0 筆議題、0 筆 v1 系統待辦；repair 未裝；磁碟 9.6G。
v2：Helpdesk dev-18.0 5e7299b（dobtor_helpdesk 18.0.3.0.0、dobtor_helpdesk_website 18.0.2.0.0），
v1 的 6 個橋接（messaging／crm／meeting／project／timesheet／sale）已從 repo 移除。

  1. 確認目標：實例名稱、9 列 helpdesk 模組列、主機 v1 版本、磁碟 ≥ 5G
  2. 掃描 Helpdesk dev-18.0（分支 222975），確認目錄版本（必要時確認暫停中的大量移除）
  3. 先備份：以現有程式更新 dobtor_mail_activity（列 3955，含備份；網站照常）
  4. 卸載 6 個 v1 橋接（趁 v1 程式還在主機上；卸載會重啟一次）
  5. 下載核心與網站 → 立刻更新核心（下載後到更新完成前整站 500，連著做）
  6. 清除 6 個橋接列（刪主機上的舊原始碼與控制台列，避免日後被自動安裝）；
     刪除指向舊 Dobtor-Manufacture 的重複列 21829（從未下載，只刪控制台記錄）
  7. 驗證：版本、資料表、別名、狀態設定、log、登入頁

用法（寫入正式機，請使用者執行）：
  python3 tools/knowledge/deploy/deploy_helpdesk_v2_49.py            # 全部
  python3 tools/knowledge/deploy/deploy_helpdesk_v2_49.py --from 5   # 從第 5 步接續
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402

HELPDESK = {'repo': 763, 'branch': 222975}
BACKUP_ROW = 3955  # dobtor_mail_activity
CORE = ('dobtor_helpdesk', '18.0.3.0.0')
WEBSITE = ('dobtor_helpdesk_website', '18.0.2.0.0')
BRIDGES = ['dobtor_helpdesk_timesheet', 'dobtor_helpdesk_project', 'dobtor_helpdesk_sale',
           'dobtor_helpdesk_meeting', 'dobtor_helpdesk_crm', 'dobtor_helpdesk_messaging']
DUP_ROW = 21829  # dobtor_helpdesk，指向舊 Dobtor-Manufacture，從未下載
NAMES = [CORE[0], WEBSITE[0]] + BRIDGES

SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name", (NAMES,))
for r in cr.fetchall(): print("MODULE", *r)
cr.execute("SELECT to_regclass('dobtor_helpdesk_ticket'), to_regclass('dobtor_helpdesk_state_config')"); print("TABLES", cr.fetchone())
cr.execute("SELECT column_name FROM information_schema.columns WHERE table_name='mail_activity' AND column_name='helpdesk_scope'"); print("ACTIVITY_SCOPE_COLUMN", bool(cr.fetchone()))
cr.execute("SELECT to_regclass('dobtor_helpdesk_state_config')")
if cr.fetchone()[0]:
    cr.execute("SELECT count(*) FROM dobtor_helpdesk_state_config"); print("STATE_CONFIG", cr.fetchone()[0])
cr.execute("SELECT m.model, a.alias_defaults FROM mail_alias a JOIN ir_model m ON m.id=a.alias_model_id WHERE a.alias_defaults LIKE '%%team_id%%'"); print("ALIASES", cr.fetchall())
cr.execute("SELECT count(*) FROM mail_activity"); print("ACTIVITIES", cr.fetchone()[0])
cr.execute("SELECT count(*) FROM ir_cron WHERE active"); print("ACTIVE_CRONS", cr.fetchone()[0])
'''.replace('NAMES,', repr(tuple(NAMES)) + ',')


def ssh(cmd, timeout=180):
    out = subprocess.run(base.SSH + [cmd], capture_output=True, text=True, timeout=timeout)
    return (out.stdout + out.stderr).strip()


def host():
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                         input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def host_log_tail():
    cmd = ("tail -n 4000 /etc/odoo/odoo.log | grep -E 'update END|install END|uninstall|Traceback|ParseError|invalid module'"
           " | grep -v license_session | tail -12")
    out = subprocess.run(base.SSH + ['docker', 'exec', base.CONTAINER, 'sh', '-c', cmd],
                         capture_output=True, text=True, timeout=120)
    print(out.stdout.strip())


def module_state(out, name):
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == 'MODULE' and parts[1] == name:
            return parts[2], (parts[3] if len(parts) > 3 else None)
    return None, None


def rows_by_name():
    rows = ro('infrastructure.instance_module', 'search_read',
              [('instance_id', '=', base.INSTANCE), ('technical_name', 'in', NAMES)],
              fields=['id', 'technical_name', 'state', 'op_state', 'repository_id'])
    result = {}
    for r in rows:
        if r['id'] == DUP_ROW:
            continue
        result[r['technical_name']] = r
    return result


def main():
    start = int(sys.argv[sys.argv.index('--from') + 1]) if '--from' in sys.argv else 1

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name', 'state'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    bk = ro('infrastructure.instance_module', 'read', [BACKUP_ROW], fields=['technical_name', 'instance_id'])[0]
    assert bk['technical_name'] == 'dobtor_mail_activity' and bk['instance_id'][0] == base.INSTANCE, bk
    rows = rows_by_name()
    for name, r in rows.items():
        assert r['repository_id'] and r['repository_id'][0] == HELPDESK['repo'], (name, r)
        assert r['op_state'] not in ('queued', 'running'), (name, r)
    dup = ro('infrastructure.instance_module', 'search_read', [('id', '=', DUP_ROW)],
             fields=['technical_name', 'instance_id', 'repository_id', 'actual_commit'])
    out = host()
    if start <= 1:
        assert module_state(out, CORE[0]) == ('installed', '18.0.2.1.0'), '主機核心不是 v1 18.0.2.1.0，停止'
        df = ssh("df -BG / | tail -1 | awk '{print $4}'")
        print(f'  實例 49 {inst["display_name"]}（{inst["state"]}），磁碟剩 {df}；列 {sorted((n, r["id"]) for n, r in rows.items())}')
        assert int(df.rstrip('G')) >= 5, '磁碟剩不到 5G，先清舊備份再部署'
        if dup:
            d = dup[0]
            assert d['technical_name'] == 'dobtor_helpdesk' and d['instance_id'][0] == base.INSTANCE \
                and d['repository_id'][1] == 'Dobtor-Manufacture' and not d['actual_commit'], d

    if start <= 2:
        base.step(2, '掃描 Helpdesk dev-18.0')
        try:
            rw('github.repository.branch', 'action_scan_now', [HELPDESK['branch']], unsafe=True)
        except Exception as e:  # noqa: BLE001
            print('  掃描回報：', str(e)[:300])
        bfields = ro('github.repository.branch', 'fields_get', [], attributes=['type'])
        br = ro('github.repository.branch', 'read', [HELPDESK['branch']],
                fields=[f for f in ('scan_hold', 'scan_error') if f in bfields])[0]
        if br.get('scan_error'):
            print('  掃描錯誤：', br['scan_error'][:300])
        if br.get('scan_hold'):
            print('  大量移除暫停（v1 橋接已從 repo 移除）→ 確認移除並重掃')
            rw('github.repository.branch', 'action_confirm_held_removals', [HELPDESK['branch']], unsafe=True)
        for name, ver in (CORE, WEBSITE):
            v = base.module_version_id(name, HELPDESK)
            assert v['version'] == ver, (name, v)
        print('  目錄版本正確：', CORE, WEBSITE)

    if start <= 3:
        base.step(3, '先備份（以現有程式更新 dobtor_mail_activity，網站照常）')
        rw('infrastructure.instance_module', 'action_direct_update', [BACKUP_ROW],
           unsafe=True, context={'pre_update_backup': True})
        if wait_rows([BACKUP_ROW], '更新（含備份）')[0]['op_state'] != 'done':
            raise SystemExit('備份沒有完成，停止（尚未動到議題模組）')

    if start <= 4:
        base.step(4, '卸載 6 個 v1 橋接（v1 程式還在主機上）')
        rows = rows_by_name()
        ids = [rows[n]['id'] for n in BRIDGES if n in rows and rows[n]['state'] == 'installed']
        if ids:
            rw('infrastructure.instance_module', 'action_direct_uninstall', ids, unsafe=True)
            wait_rows(ids, '卸載橋接')
        out = host()
        still = [n for n in BRIDGES if module_state(out, n)[0] == 'installed']
        if still:
            host_log_tail()
            raise SystemExit(f'★ 橋接沒有卸載：{still}，停止（核心仍是 v1，網站正常）')
        print('  6 個橋接已卸載')

    if start <= 5:
        base.step(5, '下載核心與網站 → 立刻更新核心（下載後到更新完成前整站 500）')
        rows = rows_by_name()
        core_id, web_id = rows[CORE[0]]['id'], rows[WEBSITE[0]]['id']
        for rid, name in ((core_id, CORE[0]), (web_id, WEBSITE[0])):
            rw('infrastructure.instance_module', 'action_direct_download', [rid], unsafe=True)
            if wait_rows([rid], f'下載 {name}')[0]['op_state'] != 'done':
                raise SystemExit(f'★ {name} 下載失敗，停止。已下載的部分是新碼舊庫：修正後用 --from 5 重跑')
        rw('infrastructure.instance_module', 'action_direct_update', [core_id], unsafe=True)
        wait_rows([core_id], f'更新 {CORE[0]}')
        out = host()
        if module_state(out, WEBSITE[0]) != ('installed', WEBSITE[1]):
            rw('infrastructure.instance_module', 'action_direct_update', [web_id], unsafe=True)
            wait_rows([web_id], f'更新 {WEBSITE[0]}')
            out = host()
        host_log_tail()
        bad = [n for n, v in (CORE, WEBSITE) if module_state(out, n) != ('installed', v)]
        if bad:
            raise SystemExit(f'★ 沒升到新版：{bad}。先看上面 update END rc=，不要往下做')
        print('  登入頁 200：', login_ok())

    if start <= 6:
        base.step(6, '清除橋接列與舊原始碼；刪除重複列 21829')
        rows = rows_by_name()
        for name in BRIDGES:
            r = rows.get(name)
            if not r:
                continue
            if r['state'] != 'uninstalled':
                print(f'  ⚠ {name} 列狀態 {r["state"]}，略過')
                continue
            try:
                rw('infrastructure.instance_module', 'action_direct_retire', [r['id']], unsafe=True)
                print(f'  {name} 列 {r["id"]} 已清除')
            except Exception as e:  # noqa: BLE001
                print(f'  ⚠ {name} 清除失敗：{str(e)[:300]}')
        if ro('infrastructure.instance_module', 'search_count', [('id', '=', DUP_ROW)]):
            rw('infrastructure.instance_module', 'unlink', [DUP_ROW], unsafe=True)
            print(f'  重複列 {DUP_ROW} 已刪除（只刪控制台記錄）')
        print('  主機 Helpdesk 目錄：', ssh('ls /opt/odoo/env00000115/Prod_admin/sources/Dobtor/Helpdesk/ | tr "\\n" " "'))

    base.step(7, '驗證')
    out = host()
    host_log_tail()
    ok = all(module_state(out, n) == ('installed', v) for n, v in (CORE, WEBSITE)) \
        and not any(module_state(out, n)[0] == 'installed' for n in BRIDGES)
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ v2 核心與網站已上線、v1 橋接已卸載' if ok else '⚠ 有模組不在預期狀態，看上面 MODULE 行')


if __name__ == '__main__':
    main()
