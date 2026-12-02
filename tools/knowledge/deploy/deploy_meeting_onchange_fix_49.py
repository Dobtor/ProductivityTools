"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：df16d7a 會議記錄 onchange NewId 修正（2026-12-02）。

  dobtor_meeting_minutes          18.0.4.2.0 → 18.0.4.2.1
  dobtor_meeting_minutes_project  18.0.1.0.0 → 18.0.1.0.1
  dobtor_meeting_minutes_crm      18.0.1.0.0 → 18.0.1.0.1
  只改 Python，沒有欄位異動；下載後到更新前舊庫新碼可正常運作。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402
from deploy_timesheet_cost_49 import row_of, host_log_tail  # noqa: E402
import deploy_presales_cost_49 as pc  # noqa: E402

PT = base.PT
UPGRADE = [('dobtor_meeting_minutes', '18.0.4.2.0', '18.0.4.2.1'),
           ('dobtor_meeting_minutes_project', '18.0.1.0.0', '18.0.1.0.1'),
           ('dobtor_meeting_minutes_crm', '18.0.1.0.0', '18.0.1.0.1')]
pc.ALL = [n for n, *_ in UPGRADE]
pc.SQL = pc.SQL.replace(repr(tuple(pc.ALL and [
    'dobtor_mail_activity_project', 'dobtor_mail_activity_crm', 'dobtor_meeting_minutes',
    'dobtor_meeting_minutes_project', 'dobtor_meeting_minutes_crm'])), repr(tuple(pc.ALL)))


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    rows = {}
    for name, *_ in UPGRADE:
        r = row_of(name)
        assert r and r['state'] == 'installed' and r['op_state'] not in ('queued', 'running'), (name, r)
        rows[name] = r['id']
    out = pc.host()
    for name, old, _new in UPGRADE:
        assert pc.installed(out, name, old), f'{name} 主機版本不是 {old}'
    print(f'  目標正確：實例 49 {inst["display_name"]}，列 {rows}')

    base.step(2, '掃描模組目錄')
    rw('github.repository.branch', 'action_scan_now', [PT['branch']], unsafe=True)
    for name, _old, new in UPGRADE:
        assert base.module_version_id(name, PT)['version'] == new, name

    base.step(3, '下載三個模組')
    for name, *_ in UPGRADE:
        rw('infrastructure.instance_module', 'action_direct_download', [rows[name]], unsafe=True)
        if wait_rows([rows[name]], f'下載 {name}')[0]['op_state'] != 'done':
            raise SystemExit(f'{name} 下載失敗，停止')

    base.step(4, '更新（含更新前備份）')
    rw('infrastructure.instance_module', 'action_direct_update', [rows['dobtor_meeting_minutes']],
       unsafe=True, context={'pre_update_backup': True})
    wait_rows([rows['dobtor_meeting_minutes']], '更新 dobtor_meeting_minutes')
    out = pc.host()
    for name, _old, new in UPGRADE[1:]:
        if not pc.installed(out, name, new):
            rw('infrastructure.instance_module', 'action_direct_update', [rows[name]], unsafe=True)
            wait_rows([rows[name]], f'更新 {name}')
    base.step(5, '驗證')
    out = pc.host()
    host_log_tail()
    ok = all(pc.installed(out, n, v) for n, _o, v in UPGRADE)
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 三個模組都到新版' if ok else '⚠ 有模組不在預期版本')


if __name__ == '__main__':
    main()
