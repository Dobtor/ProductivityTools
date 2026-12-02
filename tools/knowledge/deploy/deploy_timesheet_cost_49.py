"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：安裝 Dobtor-HR 4e42b3f 工時成本三模組（2026-12-02）。

  新安裝（依序）：
    dobtor_hr_timesheet_cost          18.0.1.0.0  引擎（預設手動來源、無費率 → 沿用員工時薪成本，行為不變）
    dobtor_hr_timesheet_cost_payroll  18.0.1.0.0  Dobtor-HR 薪資來源（只在來源＝payroll 才動作）
    dobtor_hr_holiday_timesheet       18.0.1.0.0  請假×工時表衝突修正；會連帶安裝 Odoo 的
                                                  project_timesheet_holidays（之後新核准的請假會產生工時，不回溯）
  ProductivityTools 的模組已在最新版（b2775e9／16dd622），不動。

  1. 確認目標：實例 49、相依已安裝、三個新模組未安裝
  2. 掃描 Dobtor-HR dev-18.0（分支 29），確認目錄版本
  3. 先備份：以現有程式更新 dobtor_meeting_minutes（含更新前備份），網站不受影響
  4. 依序新增模組列 → 下載 → 安裝
  5. 驗證：版本、主機 log、排程數、登入頁
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402

HR = {'repo': 100, 'branch': 29}
NEW = [('dobtor_hr_timesheet_cost', '18.0.1.0.0'),
       ('dobtor_hr_timesheet_cost_payroll', '18.0.1.0.0'),
       ('dobtor_hr_holiday_timesheet', '18.0.1.0.0')]
DEPS = ['hr_timesheet', 'project_account', 'dobtor_hr_attendance', 'dobtor_hr_holiday']
ALL = [n for n, _ in NEW] + DEPS + ['project_timesheet_holidays', 'dobtor_meeting_minutes']

SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name", (tuple(NAMES),))
for r in cr.fetchall(): print("MODULE", *r)
cr.execute("SELECT count(*), coalesce(sum(amount),0) FROM account_analytic_line WHERE project_id IS NOT NULL")
print("TIMESHEETS", cr.fetchone())
cr.execute("SELECT count(*) FROM ir_cron WHERE active"); print("ACTIVE_CRONS", cr.fetchone()[0])
'''.replace('tuple(NAMES)', repr(tuple(ALL)))


def host():
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                         input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def host_log_tail():
    cmd = ("tail -n 4000 /etc/odoo/odoo.log | grep -E 'update END|install END|Traceback|ParseError'"
           " | grep -v license_session | tail -12")
    out = subprocess.run(base.SSH + ['docker', 'exec', base.CONTAINER, 'sh', '-c', cmd],
                         capture_output=True, text=True, timeout=120)
    print(out.stdout.strip())


def row_of(name):
    rows = ro('infrastructure.instance_module', 'search_read',
              [('instance_id', '=', base.INSTANCE), ('technical_name', '=', name)],
              fields=['id', 'state', 'op_state'])
    return rows[0] if rows else None


def main():
    start = int(sys.argv[sys.argv.index('--from') + 1]) if '--from' in sys.argv else 1

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    out = host()
    for d in DEPS:
        assert f'MODULE {d} installed' in out, f'相依 {d} 未安裝，停止'
    if start <= 1:
        for name, _v in NEW:
            assert f'MODULE {name} installed' not in out, f'{name} 已安裝？停止'
    mm = row_of('dobtor_meeting_minutes')
    assert mm and mm['op_state'] not in ('queued', 'running'), mm
    print(f'  目標正確：實例 49 {inst["display_name"]}')

    if start <= 2:
        base.step(2, '掃描 Dobtor-HR 模組目錄')
        rw('github.repository.branch', 'action_scan_now', [HR['branch']], unsafe=True)
        for name, new in NEW:
            v = base.module_version_id(name, HR)
            assert v['version'] == new, (name, v)
        print('  目錄版本正確')

    if start <= 3:
        base.step(3, '先備份（以現有程式更新 dobtor_meeting_minutes，網站不受影響）')
        rw('infrastructure.instance_module', 'action_direct_update', [mm['id']],
           unsafe=True, context={'pre_update_backup': True})
        if wait_rows([mm['id']], '更新（含備份）')[0]['op_state'] != 'done':
            raise SystemExit('備份沒有完成，停止（尚未動到任何新模組）')

    if start <= 4:
        base.step(4, '依序新增、下載、安裝三個新模組')
        for name, _v in NEW:
            r = row_of(name)
            if r:
                rid = r['id']
                print(f'  {name} 已有模組列 {rid}')
            else:
                vid = base.module_version_id(name, HR)['id']
                rid = rw('infrastructure.instance_module', 'create', [{
                    'instance_id': base.INSTANCE, 'repository_id': HR['repo'], 'branch_id': HR['branch'],
                    'module_id': vid, 'module_type': 'custom', 'install_mode': 'install',
                }], unsafe=True)
                rid = rid[0] if isinstance(rid, list) else rid
                print(f'  {name} 新增模組列 {rid}')
            if wait_rows([rid], '確認')[0]['state'] == 'installed':
                continue
            rw('infrastructure.instance_module', 'action_direct_download', [rid], unsafe=True)
            if wait_rows([rid], f'下載 {name}')[0]['op_state'] != 'done':
                raise SystemExit(f'{name} 下載失敗，停止（新模組未安裝，網站不受影響）')
            rw('infrastructure.instance_module', 'action_direct_install', [rid], unsafe=True)
            if wait_rows([rid], f'安裝 {name}')[0]['op_state'] != 'done':
                host_log_tail()
                raise SystemExit(f'{name} 安裝沒有完成，停止，看上面 log')

    base.step(5, '驗證')
    out = host()
    host_log_tail()
    ok = all(f'MODULE {n} installed {v}' in out for n, v in NEW)
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 三個模組都已安裝' if ok else '⚠ 有模組不在預期狀態，看上面 MODULE 行')


if __name__ == '__main__':
    main()
