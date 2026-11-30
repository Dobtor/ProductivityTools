"""部署會議記錄可切換服務商到實例 49 Dobtor18-Prod_admin（admin.dobtor.com）。

一次性部署腳本（2026-11-30）。透過 admin.corpaas.com 控制台的佇列執行，每步都先驗證目標再動手：

  1. 確認實例 49、模組列 3958＝dobtor_meeting_minutes
  2. 掃描 ProductivityTools(dev-18.0, 分支 99)、AI(dev-18.0, 分支 4) 模組目錄
  3. 下載 dobtor_meeting_minutes → 立刻更新（含更新前備份）
     ☠️ 下載會重啟服務，新碼要的欄位在更新前不存在 → 站台會短暫 500，兩步要連著做
  4. 新增並依序下載、安裝 dobtor_twm_speech → dobtor_meeting_minutes_twm → dobtor_ai_bridge_meeting_minutes
  5. 驗證：主機資料庫的模組版本、新資料表、排程數；登入頁 200

用法（要寫入正式機，請使用者自己執行）：
  python3 tools/knowledge/deploy/deploy_meeting_minutes_49.py            # 全部
  python3 tools/knowledge/deploy/deploy_meeting_minutes_49.py --from 4   # 從第 4 步接續
"""
import argparse
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from rpc import ro, rw  # noqa: E402

INSTANCE = 49
INSTANCE_NAME = 'Dobtor18-Prod_admin'
CORE_ROW = 3958
PT = {'repo': 37, 'branch': 99}
AI = {'repo': 97, 'branch': 4}
NEW_MODULES = [  # 依安裝順序
    ('dobtor_twm_speech', AI, '18.0.1.0.0'),
    ('dobtor_meeting_minutes_twm', PT, '18.0.1.0.0'),
    ('dobtor_ai_bridge_meeting_minutes', AI, '18.0.1.0.0'),
]
CORE_VERSION = '18.0.4.0.0'
SSH = ['ssh', '-o', 'BatchMode=yes', 'corpaas01']
CONTAINER = 'odoo-dobtor18-prod_admin'
POLL_TIMEOUT = 40 * 60

VERIFY_SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name",
           (("dobtor_meeting_minutes", "dobtor_twm_speech", "dobtor_meeting_minutes_twm",
             "dobtor_ai_bridge_meeting_minutes", "dobtor_corpaas_knowledge_proposal",
             "dobtor_corpaas_knowledge_proposal_project"),))
for r in cr.fetchall(): print("MODULE", *r)
cr.execute("SELECT to_regclass('note_summary_log'), to_regclass('note_summary_template'), to_regclass('twm_speech_account')")
print("TABLES", cr.fetchone())
cr.execute("SELECT count(*) FROM note_summary_template"); print("TEMPLATES", cr.fetchone()[0])
cr.execute("SELECT column_name FROM information_schema.columns WHERE table_name='note_recording' AND column_name='transcription_provider'")
print("RECORDING_PROVIDER_COLUMN", bool(cr.fetchone()))
cr.execute("SELECT count(*) FROM ir_cron WHERE active"); print("ACTIVE_CRONS", cr.fetchone()[0])
cr.execute("SELECT count(*) FROM note_note WHERE note_type='meeting'"); print("MEETING_NOTES", cr.fetchone()[0])
'''


def step(n, title):
    print(f'\n=== 步驟 {n}：{title}', flush=True)


def wait_rows(row_ids, label):
    """等模組列的佇列作業結束；回傳最後狀態。"""
    t0 = time.time()
    last = None
    while time.time() - t0 < POLL_TIMEOUT:
        rows = ro('infrastructure.instance_module', 'read', row_ids,
                  fields=['technical_name', 'op_state', 'op_message', 'state', 'current_revision'])
        states = {r['technical_name']: r['op_state'] for r in rows}
        if states != last:
            print(f'  [{int(time.time() - t0)}s] {label}: {states}', flush=True)
            last = states
        if all(s not in ('queued', 'running') for s in states.values()):
            for r in rows:
                if r['op_state'] != 'done':
                    print(f"  ⚠ {r['technical_name']} op_state={r['op_state']} message={(r['op_message'] or '')[:400]}")
            return rows
        time.sleep(10)
    raise SystemExit(f'{label}：等候逾時 {POLL_TIMEOUT}s，請到控制台看佇列')


def verify_host():
    out = subprocess.run(SSH + ['docker', 'exec', '-i', CONTAINER, 'python3', '-'],
                         input=VERIFY_SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def login_ok():
    req = urllib.request.Request('https://admin.dobtor.com/web/login', headers={
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/120 Safari/537.36'})
    for _ in range(12):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status == 200:
                    return True
        except Exception as e:  # noqa: BLE001
            print('  登入頁尚未就緒：', e)
        time.sleep(10)
    return False


def module_version_id(name, target):
    rows = ro('odoo.module.version', 'search_read',
              [('technical_name', '=', name), ('repository_branch_id', '=', target['branch'])],
              fields=['id', 'version'])
    if len(rows) != 1:
        raise SystemExit(f'模組目錄找不到唯一的 {name}（分支 {target["branch"]}）：{rows}')
    return rows[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=1)
    start = ap.parse_args().start

    step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [INSTANCE], fields=['display_name', 'state'])[0]
    core = ro('infrastructure.instance_module', 'read', [CORE_ROW],
              fields=['technical_name', 'instance_id', 'state', 'op_state'])[0]
    assert inst['display_name'] == INSTANCE_NAME, inst
    assert core['technical_name'] == 'dobtor_meeting_minutes' and core['instance_id'][0] == INSTANCE, core
    assert core['op_state'] not in ('queued', 'running'), core
    print(f"  實例 {INSTANCE} {inst['display_name']}（{inst['state']}）；核心列 {CORE_ROW} 狀態 {core['state']}")
    print('  部署前：'); verify_host()

    if start <= 2:
        step(2, '掃描模組目錄')
        for b in (PT['branch'], AI['branch']):
            rw('github.repository.branch', 'action_scan_now', [b], unsafe=True)
            print(f'  分支 {b} 掃描完成')
        core_ver = module_version_id('dobtor_meeting_minutes', PT)
        assert core_ver['version'] == CORE_VERSION, f'目錄裡核心版本是 {core_ver["version"]}，預期 {CORE_VERSION}'
        for name, target, ver in NEW_MODULES:
            v = module_version_id(name, target)
            assert v['version'] == ver, (name, v)
        print('  目錄已有核心 18.0.4.0.0 與三個新模組')

    if start <= 3:
        step(3, '下載並更新 dobtor_meeting_minutes（下載後站台會短暫 500，直到更新完成）')
        rw('infrastructure.instance_module', 'action_direct_download', [CORE_ROW], unsafe=True)
        rows = wait_rows([CORE_ROW], '下載')
        if rows[0]['op_state'] != 'done':
            raise SystemExit('核心下載失敗，停止（站台此時跑舊碼，DB 未動）')
        rw('infrastructure.instance_module', 'action_direct_update', [CORE_ROW], unsafe=True,
           context={'pre_update_backup': True})
        wait_rows([CORE_ROW], '更新（含備份）')
        out = verify_host()
        if f'MODULE dobtor_meeting_minutes installed {CORE_VERSION}' not in out:
            raise SystemExit('★ 核心沒有升到 18.0.4.0.0：先看主機 odoo.log 的 [CorPaaS] update END rc=，不要往下做')

    if start <= 4:
        step(4, '新增並安裝三個新模組')
        row_ids = []
        for name, target, _ver in NEW_MODULES:
            existing = ro('infrastructure.instance_module', 'search_read',
                          [('instance_id', '=', INSTANCE), ('technical_name', '=', name)], fields=['id'])
            if existing:
                row_ids.append(existing[0]['id'])
                print(f'  {name} 已有模組列 {existing[0]["id"]}')
                continue
            vid = module_version_id(name, target)['id']
            new_id = rw('infrastructure.instance_module', 'create', [{
                'instance_id': INSTANCE, 'repository_id': target['repo'], 'branch_id': target['branch'],
                'module_id': vid, 'module_type': 'custom', 'install_mode': 'install',
            }], unsafe=True)
            new_id = new_id[0] if isinstance(new_id, list) else new_id
            row_ids.append(new_id)
            print(f'  {name} 新增模組列 {new_id}')
        for rid, (name, _t, _v) in zip(row_ids, NEW_MODULES):
            rw('infrastructure.instance_module', 'action_direct_download', [rid], unsafe=True)
            rows = wait_rows([rid], f'下載 {name}')
            if rows[0]['op_state'] != 'done':
                raise SystemExit(f'{name} 下載失敗，停止')
        for rid, (name, _t, _v) in zip(row_ids, NEW_MODULES):
            state = ro('infrastructure.instance_module', 'read', [rid], fields=['state'])[0]['state']
            if state == 'installed':
                print(f'  {name} 已安裝，略過')
                continue
            rw('infrastructure.instance_module', 'action_direct_install', [rid], unsafe=True)
            wait_rows([rid], f'安裝 {name}')

    step(5, '驗證')
    out = verify_host()
    ok = all(f'MODULE {n} installed {v}' in out for n, _t, v in NEW_MODULES) and \
        f'MODULE dobtor_meeting_minutes installed {CORE_VERSION}' in out
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 四個模組都已安裝到預期版本' if ok else '⚠ 有模組不在預期狀態，請看上面 MODULE 行')
    print('  ★ 排程數請和部署前比對（部署前 79 支 active；新增 1 支摘要輪詢排程）')


if __name__ == '__main__':
    main()
