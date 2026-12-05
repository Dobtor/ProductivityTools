"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：服務支援 v2.1（2026-12-05）。

Helpdesk dev-18.0 aec4d8f：dobtor_helpdesk 18.0.4.0.0（服務＝提報、內部歸屬、工作待辦掛在提報上、
  提報追蹤、SLA 狀態分組、客戶服務支援團隊；遷移修 18.0.3.0.2 留下的範本／排程英文原文）、
  dobtor_meeting_minutes_helpdesk 18.0.1.0.1。
PT dev-18.0 3a1f32a：dobtor_mail_activity 18.0.3.0.4（「活動類型」顯示為「安排動作」）。
Contract：dobtor_contract_helpdesk（C5）等合約 session 回報 commit 後再加（--with-c5）。

★ 4 筆「專案」歸屬的舊議題（HD/00002～00005，掛在任務 266，RISEN 需求）**預設不刪**：
  18.0.4.0.0 pre-migrate 會把它們轉成一般待辦（清編號、狀態，保留內容與任務）。
  要刪才加 --delete-project-issues。

  1. 確認：實例、模組列、無進行中作業、磁碟
  2. 掃描 ProductivityTools、Helpdesk（--with-c5 時加 Contract），確認目錄版本
  3. （--backup）以現有程式更新 dobtor_mail_activity 做更新前備份（磁碟要 ≥ 5G）
  4. （--delete-project-issues）刪 4 筆專案議題
  5. 下載 dobtor_mail_activity → 更新
  6. 下載 dobtor_helpdesk → 更新（v2.1 遷移；期間後台待辦可能短暫異常）
  7. 下載 dobtor_meeting_minutes_helpdesk → 更新
  8. （--with-c5）下載 dobtor_contract_helpdesk → 更新
  9. 驗證：版本、提報只剩服務、SLA 狀態只有服務、提報安排動作、範本英文原文、登入頁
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
CONTRACT = {'repo': 764, 'branch': 222977}
MA_ROW, CORE_ROW, MMH_ROW, C5_ROW = 3955, 21827, 21847, 21838
ROWS = {MA_ROW: 'dobtor_mail_activity', CORE_ROW: 'dobtor_helpdesk',
        MMH_ROW: 'dobtor_meeting_minutes_helpdesk', C5_ROW: 'dobtor_contract_helpdesk'}
VERSIONS = {
    'dobtor_mail_activity': ('pt', '18.0.3.0.4'),
    'dobtor_helpdesk': ('hd', '18.0.4.0.0'),
    'dobtor_meeting_minutes_helpdesk': ('hd', '18.0.1.0.1'),
}
C5_VERSION = ('ct', '18.0.1.1.0')
PROJECT_ISSUES = (1516, 1517, 1518, 1519)  # HD/00002～00005

SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name", (NAMES,))
for name, state, ver in cr.fetchall():
    print("MODULE", name, state, ver)
cr.execute("SELECT helpdesk_scope, is_helpdesk, count(*), count(helpdesk_ref) FROM mail_activity "
           "WHERE helpdesk_scope IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2")
print("SCOPES", cr.fetchall())
cr.execute("SELECT DISTINCT scope FROM dobtor_helpdesk_state_config"); print("CFG_SCOPES", [r[0] for r in cr.fetchall()])
cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name='dobtor_helpdesk_state_config' AND column_name='side'")
if cr.fetchone():
    cr.execute("SELECT state, side FROM dobtor_helpdesk_state_config ORDER BY sequence"); print("SIDES", cr.fetchall())
cr.execute("SELECT t.name->>'en_US' FROM mail_template t JOIN ir_model_data d ON d.res_id = t.id "
           "AND d.model = 'mail.template' WHERE d.module = 'dobtor_helpdesk' ORDER BY 1")
print("TPL_EN", [r[0] for r in cr.fetchall()])
cr.execute("SELECT count(*) FROM mail_activity a JOIN ir_model_data d ON d.res_id = a.activity_type_id "
           "AND d.model = 'mail.activity.type' AND d.module = 'dobtor_helpdesk' "
           "AND d.name = 'mail_activity_type_report' WHERE a.is_helpdesk")
print("REPORT_TYPED", cr.fetchone()[0])
cr.execute("SELECT id, helpdesk_ref, helpdesk_scope FROM mail_activity WHERE id IN %s", (PROJECT_IDS,))
print("PROJECT_ISSUES", cr.fetchall())
'''.replace('NAMES,', repr(tuple(VERSIONS) + ('dobtor_contract_helpdesk', 'dobtor_helpdesk_website')) + ',') \
   .replace('PROJECT_IDS', repr(PROJECT_ISSUES))

DELETE_SHELL = r'''
ids = IDS
acts = env['mail.activity'].with_context(active_test=False).browse(ids).exists()
print('BEFORE', [(a.id, a.helpdesk_ref, a.helpdesk_scope) for a in acts])
assert all(a.helpdesk_scope == 'project' for a in acts), 'not project issues, stop'
acts.sudo().unlink()
env.cr.commit()
print('DELETED', len(acts))
'''.replace('IDS', repr(list(PROJECT_ISSUES)))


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


def update(row_id, name, version, step):
    rw('infrastructure.instance_module', 'action_direct_update', [row_id], unsafe=True)
    wait_rows([row_id], f'更新 {name}')
    out = host()
    v2.host_log_tail()
    if module_state(out, name) != ('installed', version):
        raise SystemExit(f'★ {name} 沒升到 {version}，先看上面 log；修正後 --from {step}')
    print('  登入頁 200：', login_ok())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=1)
    ap.add_argument('--backup', action='store_true')
    ap.add_argument('--delete-project-issues', action='store_true')
    ap.add_argument('--with-c5', action='store_true')
    args = ap.parse_args()
    start = args.start

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    for r in ro('infrastructure.instance_module', 'read', list(ROWS),
                fields=['technical_name', 'instance_id', 'op_state', 'current_revision']):
        assert r['instance_id'][0] == base.INSTANCE and r['technical_name'] == ROWS[r['id']], r
        assert r['op_state'] not in ('queued', 'running'), f'有進行中作業，停止：{r}'
        print(f'  列 {r["id"]} {r["technical_name"]} {r["current_revision"]}')
    df = v2.ssh("df -BG / | tail -1 | awk '{print $4}'")
    print(f'  實例 49 {inst["display_name"]}；磁碟剩 {df}')
    if args.backup and start <= 3:
        assert int(df.rstrip('G') or 0) >= 5, '磁碟不足 5G，先清舊備份或拿掉 --backup'
    host()

    if start <= 2:
        base.step(2, '掃描目錄')
        scan(PT['branch'])
        scan(HELPDESK['branch'])
        targets = dict(VERSIONS)
        if args.with_c5:
            scan(CONTRACT['branch'])
            targets['dobtor_contract_helpdesk'] = C5_VERSION
        for name, (repo, ver) in targets.items():
            branch = {'pt': PT, 'hd': HELPDESK, 'ct': CONTRACT}[repo]
            v = base.module_version_id(name, branch)
            assert v['version'] == ver, f'{name} 目錄版本 {v["version"]}，不是 {ver}，停止'
        print('  目錄版本正確')

    if start <= 3 and args.backup:
        base.step(3, '先備份（以現有程式更新 dobtor_mail_activity，網站照常）')
        rw('infrastructure.instance_module', 'action_direct_update', [MA_ROW],
           unsafe=True, context={'pre_update_backup': True})
        if wait_rows([MA_ROW], '更新（含備份）')[0]['op_state'] != 'done':
            raise SystemExit('備份沒有完成，停止（還沒動到任何程式）')

    if start <= 4 and args.delete_project_issues:
        base.step(4, '刪除 4 筆專案議題（HD/00002～00005）')
        cmd = ['docker', 'exec', '-i', base.CONTAINER, 'odoo', 'shell', '-c', '/etc/odoo/odoo.conf',
               '-d', 'Dobtor18_admin', '--no-http', '--max-cron-threads=0', '--log-level=warn']
        res = subprocess.run(base.SSH + cmd, input=DELETE_SHELL, capture_output=True, text=True, timeout=900)
        lines = [l for l in (res.stdout + res.stderr).splitlines()
                 if l.startswith(('BEFORE', 'DELETED')) or 'Error' in l or 'Traceback' in l]
        print('\n'.join('  ' + l for l in lines[-10:]))

    if start <= 5:
        base.step(5, '下載 dobtor_mail_activity → 更新')
        download(MA_ROW, 'dobtor_mail_activity', 5)
        update(MA_ROW, 'dobtor_mail_activity', VERSIONS['dobtor_mail_activity'][1], 5)

    if start <= 6:
        base.step(6, '下載 dobtor_helpdesk → 更新（v2.1 遷移）')
        download(CORE_ROW, 'dobtor_helpdesk', 6)
        update(CORE_ROW, 'dobtor_helpdesk', VERSIONS['dobtor_helpdesk'][1], 6)

    if start <= 7:
        base.step(7, '下載 dobtor_meeting_minutes_helpdesk → 更新')
        download(MMH_ROW, 'dobtor_meeting_minutes_helpdesk', 7)
        update(MMH_ROW, 'dobtor_meeting_minutes_helpdesk', VERSIONS['dobtor_meeting_minutes_helpdesk'][1], 7)

    if start <= 8 and args.with_c5:
        base.step(8, '下載 dobtor_contract_helpdesk（C5）→ 更新')
        if start > 2:
            # 從中途接著跑時也要確認 Contract 目錄已是新版 C5，否則下載到的還是舊程式
            scan(CONTRACT['branch'])
            v = base.module_version_id('dobtor_contract_helpdesk', CONTRACT)
            if v['version'] != C5_VERSION[1]:
                raise SystemExit(f'★ Contract 目錄的 C5 是 {v["version"]}，不是 {C5_VERSION[1]}：'
                                 f'合約 session 還沒把 C5 合併推上 Contract dev-18.0，停止（沒有下載）')
        download(C5_ROW, 'dobtor_contract_helpdesk', 8)
        update(C5_ROW, 'dobtor_contract_helpdesk', C5_VERSION[1], 8)

    base.step(9, '驗證')
    out = host()
    ok = all(module_state(out, n) == ('installed', v) for n, (_r, v) in VERSIONS.items())
    ok = ok and "CFG_SCOPES ['service']" in out and '議題追蹤' not in out.split('TPL_EN', 1)[-1].split('\n')[0] \
        and '服務支援' not in out.split('TPL_EN', 1)[-1].split('\n')[0]
    if args.with_c5:
        ok = ok and module_state(out, 'dobtor_contract_helpdesk') == ('installed', C5_VERSION[1])
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ v2.1 已上線（重新整理後台即可）' if ok else '⚠ 看上面輸出')
    if not args.with_c5:
        print('  ★ C5（dobtor_contract_helpdesk）尚未升級：合約 session 合併後用 --from 8 --with-c5 補上')


if __name__ == '__main__':
    main()
