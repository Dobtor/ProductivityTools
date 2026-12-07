"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：新建待辦與提報表單的操作調整（2026-12-07）。

PT 56082ee：dobtor_meeting_minutes 18.0.4.5.8
  建立待辦精靈的參考資料改成同已建立待辦（可點標題＋×、「加入既有的參考資料」），放在客戶右邊、內部時靠左；
  修正參考資料「加入」時前端報錯（已建立的待辦表單同一個元件，一起修好）
Helpdesk ba30dc3：dobtor_helpdesk 18.0.4.3.1
  新建待辦沒選客戶不能點商機／專案／服務，心智圖要有客戶才運作；內部不用客戶（客戶欄隱藏）；
  新建時拿掉類型與子狀態；客戶標題併入實際標題（customer_title 改為依標題計算，舊欄位資料保留不刪）；
  「無 SLA」「需付費」、來源標籤移到「提報」區塊；「回覆」前加「建立相關待辦」

只改畫面、精靈與一個計算欄位，沒有資料遷移。預設不備份（使用者 12/05 指示）。
  1. 確認：實例、兩個模組列、無進行中作業；主機目前版本
  2. 掃描 ProductivityTools 與 Helpdesk，確認目錄版本
  3. 下載 dobtor_meeting_minutes → 更新
  4. 下載 dobtor_helpdesk → 更新
  5. 驗證：版本、登入頁
中途停止：修正後用 --from N 接著跑（重跑第 3 步以後也要掃描：--from 2）。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, rw, wait_rows, login_ok  # noqa: E402
import deploy_helpdesk_v2_49 as v2  # noqa: E402
import deploy_helpdesk_scope_meeting_49 as tools  # noqa: E402

PT = base.PT
HELPDESK = v2.HELPDESK
MM_ROW, CORE_ROW = 3958, 21827
ROWS = {MM_ROW: 'dobtor_meeting_minutes', CORE_ROW: 'dobtor_helpdesk'}
VERSIONS = {
    'dobtor_meeting_minutes': (PT, '18.0.4.5.8'),
    'dobtor_helpdesk': (HELPDESK, '18.0.4.3.1'),
}

SQL = r'''
import configparser, psycopg2
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
cn = psycopg2.connect(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
                      password=o.get("db_password"), dbname="Dobtor18_admin")
cn.set_session(readonly=True); cr = cn.cursor()
cr.execute("SELECT name, state, latest_version FROM ir_module_module WHERE name IN %s ORDER BY name", (NAMES,))
for name, state, ver in cr.fetchall():
    print("MODULE", name, state, ver)
'''.replace('NAMES,', repr(tuple(VERSIONS)) + ',')


def host():
    out = tools.subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-'],
                               input=SQL, capture_output=True, text=True, timeout=120)
    print(out.stdout.strip() or out.stderr.strip())
    return out.stdout


def update(row, name, step):
    tools.download(row, name, step)
    rw('infrastructure.instance_module', 'action_direct_update', [row], unsafe=True)
    wait_rows([row], f'更新 {name}')
    out = host()
    tools.host_log_tail()
    if tools.module_state(out, name) != ('installed', VERSIONS[name][1]):
        raise SystemExit(f'★ {name} 沒升到預期版本，先看上面 log；修正後 --from {step}')
    print('  登入頁 200：', login_ok())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=1)
    start = ap.parse_args().start

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    print(f'  實例 49 {inst["display_name"]}')
    for row, name in ROWS.items():
        r = ro('infrastructure.instance_module', 'read', [row],
               fields=['technical_name', 'instance_id', 'op_state', 'current_revision', 'state'])[0]
        assert r['technical_name'] == name and r['instance_id'][0] == base.INSTANCE, r
        assert r['op_state'] not in ('queued', 'running'), f'有進行中作業，停止：{r}'
        print(f'  列 {row} {name} {r["state"]} {r["current_revision"]}')
    host()

    if start <= 2:
        base.step(2, '掃描目錄')
        tools.scan(PT['branch'])
        tools.scan(HELPDESK['branch'])
        for name, (repo, ver) in VERSIONS.items():
            v = base.module_version_id(name, repo)
            assert v['version'] == ver, f'{name} 目錄版本 {v["version"]}，不是 {ver}，停止'
        print('  目錄版本正確')

    if start <= 3:
        base.step(3, '下載 dobtor_meeting_minutes → 更新')
        update(MM_ROW, 'dobtor_meeting_minutes', 3)

    if start <= 4:
        base.step(4, '下載 dobtor_helpdesk → 更新')
        update(CORE_ROW, 'dobtor_helpdesk', 4)

    base.step(5, '驗證')
    out = host()
    tools.host_log_tail()
    ok = all(tools.module_state(out, n) == ('installed', v) for n, (_, v) in VERSIONS.items())
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 已上線（重新整理後台即可）' if ok else '⚠ 有模組不在預期狀態，看上面 MODULE 行')


if __name__ == '__main__':
    main()
