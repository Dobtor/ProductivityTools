"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：部署 3e62e93 設定位置提示修正（2026-11-30）。

只改提示文字＋小版號，沒有資料結構變動 → 不做更新前備份。
  1. 確認目標列（3958 dobtor_meeting_minutes、21715 dobtor_meeting_minutes_twm，皆屬實例 49）
  2. 掃描 ProductivityTools dev-18.0（分支 99），確認目錄版本
  3. 兩列各自下載（只換該模組目錄，各重啟一次）
  4. 更新核心（-u 會連帶更新依賴它的 _twm）；_twm 版本沒跟上才另外更新
  5. 驗證主機 DB 版本、登入頁 200
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, verify_host, login_ok  # noqa: E402

ROWS = {3958: ('dobtor_meeting_minutes', '18.0.4.0.1'), 21715: ('dobtor_meeting_minutes_twm', '18.0.1.0.1')}


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    for rid, (name, _v) in ROWS.items():
        r = ro('infrastructure.instance_module', 'read', [rid], fields=['technical_name', 'instance_id', 'state', 'op_state'])[0]
        assert r['technical_name'] == name and r['instance_id'][0] == base.INSTANCE and r['state'] == 'installed', r
        assert r['op_state'] not in ('queued', 'running'), r
    print('  目標正確：實例 49，兩列皆已安裝且無進行中作業')

    base.step(2, '掃描模組目錄')
    rw('github.repository.branch', 'action_scan_now', [base.PT['branch']], unsafe=True)
    for rid, (name, ver) in ROWS.items():
        v = base.module_version_id(name, base.PT)
        assert v['version'] == ver, (name, v)
    print('  目錄版本正確')

    base.step(3, '下載')
    for rid, (name, _v) in ROWS.items():
        rw('infrastructure.instance_module', 'action_direct_download', [rid], unsafe=True)
        if wait_rows([rid], f'下載 {name}')[0]['op_state'] != 'done':
            raise SystemExit(f'{name} 下載失敗，停止')

    base.step(4, '更新核心')
    rw('infrastructure.instance_module', 'action_direct_update', [3958], unsafe=True)
    wait_rows([3958], '更新 dobtor_meeting_minutes')
    out = verify_host()
    if 'MODULE dobtor_meeting_minutes installed 18.0.4.0.1' not in out:
        raise SystemExit('★ 核心沒有升到 18.0.4.0.1，看主機 odoo.log 的 update END rc=')
    if 'MODULE dobtor_meeting_minutes_twm installed 18.0.1.0.1' not in out:
        rw('infrastructure.instance_module', 'action_direct_update', [21715], unsafe=True)
        wait_rows([21715], '更新 dobtor_meeting_minutes_twm')

    base.step(5, '驗證')
    out = verify_host()
    ok = all(f'MODULE {n} installed {v}' in out for n, v in ROWS.values())
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 兩個模組都到預期版本' if ok else '⚠ 版本不符，看上面 MODULE 行')


if __name__ == '__main__':
    main()
