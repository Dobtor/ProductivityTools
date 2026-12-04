"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：在容器內直接卸載 6 個議題 v1 橋接（2026-12-04）。

控制台卸載被「資料庫還沒有對應到方案，暫不開放卸載模組」擋下（CorPaaS 防護）；
使用者同意改在容器內以 Odoo shell 卸載。這 6 個模組沒有資料（v1 議題 0 筆）。

  1. 確認：容器、資料庫、6 個模組都是已安裝、核心仍是 v1
  2. 容器內 odoo shell：button_immediate_uninstall（不碰其他模組）
  3. 重啟容器 → 登入頁 200
  4. 控制台 6 列狀態寫成「未安裝」（之後主腳本第 6 步才能清除）
接著執行：deploy_helpdesk_v2_49.py --from 5
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, login_ok  # noqa: E402
import deploy_helpdesk_v2_49 as v2  # noqa: E402

BRIDGES = v2.BRIDGES

SHELL = r'''
names = NAMES
Module = env['ir.module.module']
mods = Module.search([('name', 'in', names), ('state', '=', 'installed')])
core = Module.search([('name', '=', 'dobtor_helpdesk')])
print('CORE', core.state, core.latest_version)
assert core.latest_version == '18.0.2.1.0', 'core is not v1, stop'
print('BEFORE', sorted(mods.mapped('name')))
if mods:
    mods.button_immediate_uninstall()
env.cr.commit()
after = Module.search([('name', 'in', names)])
print('AFTER', sorted((m.name, m.state) for m in after))
'''.replace('NAMES', repr(BRIDGES))


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    out = v2.host()
    assert v2.module_state(out, 'dobtor_helpdesk') == ('installed', '18.0.2.1.0'), '核心不是 v1，停止'
    installed = [n for n in BRIDGES if v2.module_state(out, n)[0] == 'installed']
    print(f'  實例 49 {inst["display_name"]}；容器 {base.CONTAINER}；待卸載 {installed}')

    if installed:
        base.step(2, '容器內 odoo shell 卸載 6 個 v1 橋接')
        cmd = ['docker', 'exec', '-i', base.CONTAINER, 'odoo', 'shell', '-c', '/etc/odoo/odoo.conf',
               '-d', 'Dobtor18_admin', '--no-http', '--max-cron-threads=0', '--log-level=warn']
        res = subprocess.run(base.SSH + cmd, input=SHELL, capture_output=True, text=True, timeout=1800)
        lines = [l for l in (res.stdout + res.stderr).splitlines()
                 if l.startswith(('CORE', 'BEFORE', 'AFTER')) or 'Error' in l or 'Traceback' in l]
        print('\n'.join('  ' + l for l in lines[-20:]))
        out = v2.host()
        still = [n for n in BRIDGES if v2.module_state(out, n)[0] == 'installed']
        if still:
            raise SystemExit(f'★ 仍是已安裝：{still}，停止（核心仍是 v1，網站正常）')

        base.step(3, '重啟容器')
        print(v2.ssh(f'docker restart {base.CONTAINER}'))
        print('  登入頁 200：', login_ok())

    base.step(4, '控制台 6 列狀態寫成「未安裝」')
    rows = v2.rows_by_name()
    ids = [rows[n]['id'] for n in BRIDGES if n in rows]
    if ids:
        rw('infrastructure.instance_module', 'write', ids,
           {'state': 'uninstalled', 'op_state': 'done', 'op_message': '容器內卸載（控制台方案防護擋下）'},
           unsafe=True)
    for r in ro('infrastructure.instance_module', 'read', ids, fields=['technical_name', 'state']):
        print('  ', r['technical_name'], r['state'])
    print('\n完成。接著執行：python3', os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                               'deploy_helpdesk_v2_49.py'), '--from 5')


if __name__ == '__main__':
    main()
