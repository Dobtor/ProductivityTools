"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：安裝 dobtor_infrastructure_project（2026-12-06）。

PAAS dev-18.0 087a1746：新模組，專案關聯系統環境（一個環境可多個專案）、任務關聯模組（控制台模組目錄，待開發可留空）
與實例；環境表單「專案」、實例與模組表單「任務」統計按鈕。只安裝這一個模組，不更新其他模組。

  1. 確認：實例、無進行中作業
  2. 掃描 PAAS dev-18.0，確認目錄版本 18.0.1.0.0
  3. 新增模組列（沒有才新增）→ 下載 → 安裝
  4. 驗證：模組狀態、登入頁
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402
import deploy_helpdesk_scope_meeting_49 as tools  # noqa: E402

PAAS = {'repo': 42, 'branch': 79}
NEW = 'dobtor_infrastructure_project'
VERSION = '18.0.1.0.0'


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    print(f'  實例 49 {inst["display_name"]}')

    base.step(2, '掃描 PAAS 目錄')
    tools.scan(PAAS['branch'])
    v = base.module_version_id(NEW, PAAS)
    assert v['version'] == VERSION, f'{NEW} 目錄版本 {v["version"]}，不是 {VERSION}，停止'
    print('  目錄版本正確')

    base.step(3, f'{NEW}：新增模組列（沒有才新增）→ 下載 → 安裝')
    row = tools.row_of(NEW)
    if row:
        print(f'  已有模組列 {row["id"]}（{row["state"]}）')
    else:
        rid = rw('infrastructure.instance_module', 'create', [{
            'instance_id': base.INSTANCE, 'repository_id': PAAS['repo'], 'branch_id': PAAS['branch'],
            'module_id': v['id'], 'module_type': 'custom', 'install_mode': 'install',
        }], unsafe=True)
        print(f'  新增模組列 {rid[0] if isinstance(rid, list) else rid}')
        row = tools.row_of(NEW)
    assert row['op_state'] not in ('queued', 'running'), f'有進行中作業，停止：{row}'
    tools.download(row['id'], NEW, 3)
    if ro('infrastructure.instance_module', 'read', [row['id']], fields=['state'])[0]['state'] != 'installed':
        rw('infrastructure.instance_module', 'action_direct_install', [row['id']], unsafe=True)
        wait_rows([row['id']], f'安裝 {NEW}')

    base.step(4, '驗證')
    final = ro('infrastructure.instance_module', 'read', [row['id']], fields=['state', 'op_state', 'current_revision'])[0]
    print(' ', final)
    tools.host_log_tail()
    print('  登入頁 200：', login_ok())
    ok = final['state'] == 'installed' and final['op_state'] == 'done'
    print('\n結果：', '✅ 已安裝（重新整理後台即可）' if ok else '⚠ 模組不在預期狀態，看上面輸出')


if __name__ == '__main__':
    main()
