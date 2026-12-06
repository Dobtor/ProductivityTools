"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：待辦「會議記錄」可掛多份＋拿掉「歸屬」標題（2026-12-05）。

PT 858cc6e：dobtor_meeting_minutes 18.0.4.5.1（待辦／建立待辦精靈的「會議記錄」可選多份）
Helpdesk 7cc4cb0＋（提報按鈕精簡）：dobtor_helpdesk 18.0.4.0.2
  （18.0.4.0.1：建立待辦精靈拿掉「歸屬」標題；
   18.0.4.0.2：提報上方只留回覆／完成確認／指派、狀態列改 SLA 狀態、統計按鈕、完成確認可選棄案／客戶取消、
   「轉成服務提報」併入改歸屬；
   18.0.4.0.3：提報上隱藏「相關待辦」分頁、拿掉「工作待辦」統計按鈕；
   18.0.4.0.4：拿掉提報的「拆分」，改為工作待辦「轉成獨立提報」；
   18.0.4.0.5：「相關待辦」統一，提報與工作待辦＝提報＋它底下的工作，取代「工作待辦」分頁）
   18.0.4.0.5 另含改歸屬與轉移分工；18.0.4.0.6：「併入」取代「併入既有提報」；18.0.4.0.7：改歸屬心智圖全寬；18.0.4.0.8：結案（原完成確認）登記工時、一併取消工作待辦；遷移把殘留的「議題」中文改成「提報」；18.0.4.0.9：「預覽客戶畫面」改「網頁」；18.0.4.0.10：標籤方塊置中、緊急程度／重要性標籤可點選切換；18.0.4.0.11：狀態／緊急程度／重要性改成上方標籤、SLA 狀態標籤只列下一步直接切換、原因分類與處理方式改成標籤；18.0.4.0.12：狀態只當分類、選進度帶入，選單不放結案；回覆改用「回覆後進度」（同一份選項）；補「重新確認」進度；18.0.4.0.13：承接人看板（SLA 倒數、需付費、來源標籤、資料品質提醒）；18.0.4.1.1：狀態流程擴大到商機、專案、內部（依歸屬設定），完成時工時自動帶入「我方處理中」的時間
PT dobtor_mail_activity 18.0.3.0.5：「新增相關待辦」改走建立待辦精靈（帶入同一張單據）；
                        18.0.3.0.6：所有待辦表單加「併入」、表單加統計按鈕區；
                        18.0.3.0.7：清單批次「合併待辦」改叫「併入」（post-migrate 改動作中文名）；修正併入下拉搜尋報錯；
                        18.0.3.0.9：表單「相關資訊」改名「參考資料」；
                        18.0.3.0.10：完成時預設工時延伸點 _suggest_done_hours（_project 18.0.1.3.1 使用）；
                        18.0.3.0.8：「文件」按鈕改「關聯」，開關聯精靈（可彈窗開啟單據，改歸屬在精靈裡）；待辦表單「項目關聯」移到最後、分頁上方（議題核心 18.0.4.0.9 依賴其 activity_info_schedule 群組名，須先更新待辦模組）。
只補待辦模組：--skip-mm --skip-hd
PT dobtor_meeting_minutes 18.0.4.5.6：「會議記錄」改名「參考資料」、「加入既有的參考資料」，每筆標示類型（相關筆記／會議記錄）；
PT dobtor_meeting_minutes 18.0.4.5.5：會議記錄改成一行一個可點標題＋同列 ×，「加入既有會議記錄」開選擇視窗（note_links）；
PT dobtor_meeting_minutes 18.0.4.5.4：會議記錄改成可點標題的標籤（點標題整頁開啟、× 移除、輸入框加入既有的），拿掉「新增會議記錄」；
PT dobtor_meeting_minutes 18.0.4.5.3：會議記錄從分頁移到「參考資料」相關文件下面，可「新增會議記錄」；
PT dobtor_meeting_minutes 18.0.4.5.2：待辦的會議記錄改成分頁清單（日期、標題、客戶、摘要、整頁開啟）、
                        統計按鈕「會議記錄 N」、看板點來源會議記錄可開啟。
★ 順序：dobtor_mail_activity（統計按鈕區）要先於 dobtor_meeting_minutes 與 dobtor_helpdesk。
只補議題核心時用 --skip-mm（略過第 4 步會議記錄）。
主機版本 → HEAD 之間只有上述 commit（已確認：c4eca08／aec4d8f）。dobtor_helpdesk_repair 在 admin 未安裝。
只改畫面、欄位標籤與精靈欄位（新增一張精靈關聯表），預設不備份（--backup 可先做更新前備份）。

  1. 確認：實例、兩個模組列、無進行中作業
  2. 掃描 ProductivityTools 與 Helpdesk，確認目錄版本
  3. （--backup）以現有程式更新 dobtor_mail_activity，做更新前備份
  4. 下載 dobtor_meeting_minutes → 更新
  5. 下載 dobtor_helpdesk → 更新
  6. 驗證：版本、登入頁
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
MA_ROW, MM_ROW, CORE_ROW, MAP_ROW, MAC_ROW = 3955, 3958, 21827, 18486, 18469
ROWS = {MM_ROW: 'dobtor_meeting_minutes', MA_ROW: 'dobtor_mail_activity', CORE_ROW: 'dobtor_helpdesk',
        MAP_ROW: 'dobtor_mail_activity_project', MAC_ROW: 'dobtor_mail_activity_crm'}
VERSIONS = {
    'dobtor_meeting_minutes': ('pt', '18.0.4.5.7'),
    'dobtor_mail_activity': ('pt', '18.0.3.0.12'),
    'dobtor_mail_activity_project': ('pt', '18.0.1.3.2'),
    'dobtor_mail_activity_crm': ('pt', '18.0.1.2.3'),
    'dobtor_helpdesk': ('hd', '18.0.4.1.2'),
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
cr.execute("""SELECT 1 FROM information_schema.tables WHERE table_name = 'mail_activity_create_wizard_note_rel'""")
print("NOTE_REL", bool(cr.fetchone()))
'''.replace('NAMES,', repr(tuple(VERSIONS)) + ',')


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


def update(row_id, name, step, also=()):
    rw('infrastructure.instance_module', 'action_direct_update', [row_id], unsafe=True)
    wait_rows([row_id], f'更新 {name}')
    out = host()
    v2.host_log_tail()
    for n in (name,) + tuple(also):
        if module_state(out, n) != ('installed', VERSIONS[n][1]):
            raise SystemExit(f'★ {n} 沒升到 {VERSIONS[n][1]}，先看上面 log；修正後 --from {step}')
    print('  登入頁 200：', login_ok())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=1)
    ap.add_argument('--backup', action='store_true')
    ap.add_argument('--skip-mm', action='store_true', help='略過會議記錄（已是新版）')
    ap.add_argument('--skip-ma', action='store_true', help='略過待辦（已是新版）')
    ap.add_argument('--skip-hd', action='store_true', help='略過議題核心（已是新版）')
    args = ap.parse_args()
    start = args.start

    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    for r in ro('infrastructure.instance_module', 'read', list(ROWS) + [MA_ROW],
                fields=['technical_name', 'instance_id', 'op_state', 'current_revision']):
        assert r['instance_id'][0] == base.INSTANCE, r
        assert r['id'] not in ROWS or r['technical_name'] == ROWS[r['id']], r
        assert r['op_state'] not in ('queued', 'running'), f'有進行中作業，停止：{r}'
        print(f'  列 {r["id"]} {r["technical_name"]} {r["current_revision"]}')
    print(f'  實例 49 {inst["display_name"]}')
    host()

    if start <= 2:
        base.step(2, '掃描目錄')
        scan(PT['branch'])
        scan(HELPDESK['branch'])
        for name, (repo, ver) in VERSIONS.items():
            v = base.module_version_id(name, PT if repo == 'pt' else HELPDESK)
            assert v['version'] == ver, f'{name} 目錄版本 {v["version"]}，不是 {ver}，停止'
        print('  目錄版本正確')

    if start <= 3 and args.backup:
        base.step(3, '先備份（以現有程式更新 dobtor_mail_activity，網站照常）')
        rw('infrastructure.instance_module', 'action_direct_update', [MA_ROW],
           unsafe=True, context={'pre_update_backup': True})
        if wait_rows([MA_ROW], '更新（含備份）')[0]['op_state'] != 'done':
            raise SystemExit('備份沒有完成，停止（還沒動到任何程式）')

    if start <= 4 and not args.skip_ma:
        # ★ 更新待辦模組時，依賴它的議題核心也會一起升級（用主機上的檔案）。議題核心的畫面錨定待辦模組的按鈕名稱，
        #   主機上若還是舊版議題核心 → 新待辦畫面找不到舊錨點 → ParseError（12/06 18.0.3.0.8 第一次部署失敗）。
        #   所以先只下載議題核心，讓兩邊檔案同時是新版，再更新待辦模組。
        if not args.skip_hd:
            base.step(4, '先下載 dobtor_helpdesk（只下載，讓依賴它的升級用新檔）')
            download(CORE_ROW, 'dobtor_helpdesk', 4)
        if not args.skip_mm:
            base.step(4, '先下載 dobtor_meeting_minutes（只下載，理由同上）')
            download(MM_ROW, 'dobtor_meeting_minutes', 4)
        base.step(4, '先下載 dobtor_mail_activity_project（只下載，隨待辦模組一起升級）')
        download(MAP_ROW, 'dobtor_mail_activity_project', 4)
        base.step(4, '先下載 dobtor_mail_activity_crm（只下載，隨待辦模組一起升級：產業範本的商機階段）')
        download(MAC_ROW, 'dobtor_mail_activity_crm', 4)
        base.step(4, '下載 dobtor_mail_activity → 更新（議題核心一起升級）')
        download(MA_ROW, 'dobtor_mail_activity', 4)
        update(MA_ROW, 'dobtor_mail_activity', 4, also=('dobtor_mail_activity_project', 'dobtor_mail_activity_crm'))

    if start <= 5 and not args.skip_mm:
        base.step(5, '下載 dobtor_meeting_minutes → 更新（會議記錄分頁）')
        download(MM_ROW, 'dobtor_meeting_minutes', 5)
        update(MM_ROW, 'dobtor_meeting_minutes', 5)

    if start <= 6 and not args.skip_hd:
        base.step(6, '下載 dobtor_helpdesk → 更新（相關待辦統一）')
        download(CORE_ROW, 'dobtor_helpdesk', 6)
        update(CORE_ROW, 'dobtor_helpdesk', 6)

    base.step(7, '驗證')
    out = host()
    ok = all(module_state(out, n) == ('installed', v) for n, (_r, v) in VERSIONS.items()) \
        and 'NOTE_REL True' in out
    print('  登入頁 200：', login_ok())
    print('\n結果：', '✅ 已上線（重新整理後台即可）' if ok else '⚠ 看上面輸出（版本與 NOTE_REL True）')


if __name__ == '__main__':
    main()
