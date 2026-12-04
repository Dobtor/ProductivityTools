"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：建立議題預設類型（2026-12-04）。

v1→v2 升級不會載入預設類型（只在全新安裝的 post_init_hook 載入），admin 目前 0 筆。
以模組自己的資料檔 data/helpdesk_default_types.xml 建立（xmlid 與全新安裝相同），
再載入 zh_TW 翻譯（admin 只啟用 zh_TW）：
  操作支援、系統設定、資料排查（專案＋服務）、系統錯誤（三種歸屬）、需求訪談（只商機、客戶不可見）

  1. 確認：實例名稱、核心 18.0.3.0.1、目前 0 筆類型（已有資料就停，不重複建立）
  2. 容器內 odoo shell：convert_file 載入資料檔 → 更新 zh_TW 翻譯（不覆寫既有翻譯）
  3. 驗證：5 筆類型與中文名稱（不需重啟）
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, login_ok  # noqa: E402

SHELL = r'''
from odoo.tools.convert import convert_file
Type = env['dobtor.helpdesk.type'].with_context(active_test=False)
core = env['ir.module.module'].search([('name', '=', 'dobtor_helpdesk')])
print('CORE', core.latest_version, 'TYPES_BEFORE', Type.search_count([]))
assert core.latest_version == '18.0.3.0.1', 'core version mismatch'
assert Type.search_count([]) == 0, 'types already exist, stop'
convert_file(env, 'dobtor_helpdesk', 'data/helpdesk_default_types.xml', {}, mode='init', noupdate=True)
core._update_translations(filter_lang=['zh_TW'], overwrite=False)
env.cr.commit()
for t in Type.with_context(lang='zh_TW').search([], order='sequence'):
    print('TYPE', t.sequence, t.name, 'lead' if t.scope_lead else '-', 'project' if t.scope_project else '-',
          'service' if t.scope_service else '-', 'visible' if t.customer_visible else 'internal')
'''


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    print(f'  實例 49 {inst["display_name"]}；容器 {base.CONTAINER}')

    base.step(2, '容器內 odoo shell 載入預設類型與中文翻譯')
    cmd = ['docker', 'exec', '-i', base.CONTAINER, 'odoo', 'shell', '-c', '/etc/odoo/odoo.conf',
           '-d', 'Dobtor18_admin', '--no-http', '--max-cron-threads=0', '--log-level=warn']
    res = subprocess.run(base.SSH + cmd, input=SHELL, capture_output=True, text=True, timeout=900)
    lines = [l for l in (res.stdout + res.stderr).splitlines()
             if l.startswith(('CORE', 'TYPE')) or 'Error' in l or 'Traceback' in l or 'assert' in l.lower()]
    print('\n'.join('  ' + l for l in lines[-20:]))

    base.step(3, '驗證')
    ok = sum(1 for l in lines if l.startswith('TYPE ')) == 5
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 已建立 5 個預設議題類型' if ok else '⚠ 看上面輸出')


if __name__ == '__main__':
    main()
