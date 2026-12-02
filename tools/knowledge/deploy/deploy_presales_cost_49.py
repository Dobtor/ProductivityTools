"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：部署 1995580 會議記錄帶客戶／商機／專案、
商機售前成本、成本中心（2026-12-02）。

  dobtor_meeting_minutes        18.0.4.1.0 → 18.0.4.2.0
  dobtor_mail_activity_project  18.0.1.0.0 → 18.0.1.1.0（res.company 新欄位 → 下載後到更新完成前整站 500）
  dobtor_mail_activity_crm      18.0.1.0.0 → 18.0.1.1.0
  新安裝 dobtor_meeting_minutes_project → dobtor_meeting_minutes_crm
  （auto_install 在既有資料庫升級時不會自動裝，必須明確安裝）

  1. 確認目標：實例 49、三列已安裝且無進行中作業、主機版本為預期舊版、新模組未安裝
  2. 掃描 ProductivityTools dev-18.0（分支 99），確認目錄版本
  3. 先備份：以「現有程式」跑一次含備份的核心更新（網站不受影響），把備份時間移出停機窗口
  4. 連續下載三個模組 → 立刻更新（不再備份）；驗證三個都到新版
  5. 新增兩個新模組列、下載、依序安裝
  6. 驗證：版本、回填數量、登入頁、主機 log 的 update END rc
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402

PT = base.PT
UPGRADE = [  # (模組, 舊版, 新版)；更新順序：專案橋接（會連帶 CRM 橋接）→ 會議記錄
    ('dobtor_mail_activity_project', '18.0.1.0.0', '18.0.1.1.0'),
    ('dobtor_mail_activity_crm', '18.0.1.0.0', '18.0.1.1.0'),
    ('dobtor_meeting_minutes', '18.0.4.1.0', '18.0.4.2.0'),
]
NEW = [('dobtor_meeting_minutes_project', '18.0.1.0.0'), ('dobtor_meeting_minutes_crm', '18.0.1.0.0')]
ALL = [n for n, *_ in UPGRADE] + [n for n, _ in NEW]

SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name", (tuple(NAMES),))
for r in cr.fetchall(): print("MODULE", *r)
def col(t, c):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name=%s AND column_name=%s", (t, c))
    return bool(cr.fetchone())
cr.execute("SELECT count(*) FROM note_note WHERE note_type='meeting'"); print("MEETINGS", cr.fetchone()[0])
if col("note_note_customer_partner_rel", "note_id"):
    cr.execute("SELECT count(DISTINCT note_id) FROM note_note_customer_partner_rel"); print("MEETINGS_WITH_CUSTOMERS", cr.fetchone()[0])
for c in ("project_id", "lead_id"):
    if col("note_note", c):
        cr.execute(f"SELECT count(*) FROM note_note WHERE note_type='meeting' AND {c} IS NOT NULL"); print(f"MEETINGS_WITH_{c.upper()}", cr.fetchone()[0])
if col("mail_activity", "lead_id"):
    cr.execute("SELECT count(*) FILTER (WHERE lead_id IS NOT NULL) FROM mail_activity"); print("ACTIVITIES_WITH_LEAD", cr.fetchone()[0])
if col("account_analytic_line", "lead_id"):
    cr.execute("SELECT count(*), coalesce(sum(unit_amount),0) FROM account_analytic_line WHERE lead_id IS NOT NULL AND project_id IS NOT NULL"); print("TIMESHEETS_WITH_LEAD", cr.fetchone())
cr.execute("SELECT count(*) FROM ir_cron WHERE active"); print("ACTIVE_CRONS", cr.fetchone()[0])
'''.replace('tuple(NAMES)', repr(tuple(ALL)))


def host():
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                         input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def host_log_tail():
    cmd = ("tail -n 3000 /etc/odoo/odoo.log | grep -E 'update END|install END|Traceback|ParseError'"
           " | grep -v license_session | tail -12")
    out = subprocess.run(base.SSH + ['docker', 'exec', base.CONTAINER, 'sh', '-c', cmd],
                         capture_output=True, text=True, timeout=120)
    print(out.stdout.strip())


def row_of(name):
    rows = ro('infrastructure.instance_module', 'search_read',
              [('instance_id', '=', base.INSTANCE), ('technical_name', '=', name)],
              fields=['id', 'state', 'op_state'])
    return rows[0] if rows else None


def installed(out, name, version):
    return f'MODULE {name} installed {version}' in out


def main():
    start = int(sys.argv[sys.argv.index('--from') + 1]) if '--from' in sys.argv else 1
    rows = {}

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    for name, *_ in UPGRADE:
        r = row_of(name)
        assert r and r['state'] == 'installed' and r['op_state'] not in ('queued', 'running'), (name, r)
        rows[name] = r['id']
    out = host()
    if start <= 1:
        for name, old, _new in UPGRADE:
            assert installed(out, name, old), f'{name} 主機版本不是 {old}，停止（看上面 MODULE 行）'
        for name, _v in NEW:
            assert f'MODULE {name} installed' not in out, f'{name} 已安裝？停止'
    print(f'  目標正確：實例 49 {inst["display_name"]}，列 {rows}')

    if start <= 2:
        base.step(2, '掃描模組目錄')
        rw('github.repository.branch', 'action_scan_now', [PT['branch']], unsafe=True)
        for name, _old, new in UPGRADE:
            v = base.module_version_id(name, PT)
            assert v['version'] == new, (name, v)
        for name, new in NEW:
            v = base.module_version_id(name, PT)
            assert v['version'] == new, (name, v)
        print('  目錄版本正確')

    if start <= 3:
        base.step(3, '先備份（以現有程式更新核心，網站不受影響）')
        rw('infrastructure.instance_module', 'action_direct_update', [rows['dobtor_meeting_minutes']],
           unsafe=True, context={'pre_update_backup': True})
        r = wait_rows([rows['dobtor_meeting_minutes']], '更新（含備份）')[0]
        if r['op_state'] != 'done':
            raise SystemExit('備份／更新沒有完成，停止（尚未下載新程式，網站跑舊碼）')
        host_log_tail()

    if start <= 4:
        base.step(4, '下載三個模組 → 立刻更新（下載後到更新完成前整站 500）')
        for name, *_ in UPGRADE:
            rw('infrastructure.instance_module', 'action_direct_download', [rows[name]], unsafe=True)
            if wait_rows([rows[name]], f'下載 {name}')[0]['op_state'] != 'done':
                raise SystemExit(f'{name} 下載失敗，停止。★ 已下載的模組此時是新碼舊庫，'
                                 '要嘛重跑 --from 4，要嘛退回前版')
        for name in ('dobtor_mail_activity_project', 'dobtor_meeting_minutes'):
            rw('infrastructure.instance_module', 'action_direct_update', [rows[name]], unsafe=True)
            wait_rows([rows[name]], f'更新 {name}')
        out = host()
        if not installed(out, 'dobtor_mail_activity_crm', '18.0.1.1.0'):
            rw('infrastructure.instance_module', 'action_direct_update',
               [rows['dobtor_mail_activity_crm']], unsafe=True)
            wait_rows([rows['dobtor_mail_activity_crm']], '更新 dobtor_mail_activity_crm')
            out = host()
        host_log_tail()
        bad = [n for n, _o, v in UPGRADE if not installed(out, n, v)]
        if bad:
            raise SystemExit(f'★ 沒升到新版：{bad}。先看上面 update END rc=，不要往下做')
        print('  登入頁 200：', login_ok())

    if start <= 5:
        base.step(5, '新增並安裝兩個新模組')
        for name, _v in NEW:
            r = row_of(name)
            if r:
                rid = r['id']
                print(f'  {name} 已有模組列 {rid}')
            else:
                vid = base.module_version_id(name, PT)['id']
                rid = rw('infrastructure.instance_module', 'create', [{
                    'instance_id': base.INSTANCE, 'repository_id': PT['repo'], 'branch_id': PT['branch'],
                    'module_id': vid, 'module_type': 'custom', 'install_mode': 'install',
                }], unsafe=True)
                rid = rid[0] if isinstance(rid, list) else rid
                print(f'  {name} 新增模組列 {rid}')
            if wait_rows([rid], '確認')[0]['state'] == 'installed':
                continue
            rw('infrastructure.instance_module', 'action_direct_download', [rid], unsafe=True)
            if wait_rows([rid], f'下載 {name}')[0]['op_state'] != 'done':
                raise SystemExit(f'{name} 下載失敗，停止')
            rw('infrastructure.instance_module', 'action_direct_install', [rid], unsafe=True)
            wait_rows([rid], f'安裝 {name}')

    base.step(6, '驗證')
    out = host()
    host_log_tail()
    ok = all(installed(out, n, v) for n, _o, v in UPGRADE) and all(installed(out, n, v) for n, v in NEW)
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 五個模組都到預期版本' if ok else '⚠ 有模組不在預期狀態，看上面 MODULE 行')


if __name__ == '__main__':
    main()
