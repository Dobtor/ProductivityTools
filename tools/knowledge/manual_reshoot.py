#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""維護模式第 3 步：重拍人工說明書「待重拍」的截圖（Knowledge D-KN-155）。

  python3 manual_reshoot.py ~/donation_manual_build --import-id 1              # 重拍、比對，只列結果
  python3 manual_reshoot.py ~/donation_manual_build --import-id 1 --apply      # 結果分批送回 admin.corpaas.com（正式機）
  python3 manual_reshoot.py ~/donation_manual_build --import-id 1 --resend reshoot/<時間>   # 上次送失敗：重送同一批結果
  python3 manual_reshoot.py ~/donation_manual_build --import-id 1 --sync       # 把人採用的新圖換進說明書、重組成品

· 只重拍「待重拍」而且沒有被退回（等人改）的截圖。會寫入示範站的截圖工作（送出、確認、付款、匯入…）預設不重拍，
  列為「要人工重拍」；確定可以重複執行時加 --include-writes。
· 用說明書目錄的 tools/shoot.js 拍（沿用 tools/.auth_<who>.json 的已登入工作階段；密碼一律由使用者在
  tools/login.js 自己輸入）。shoot.js 會直接寫 shots/<名稱>.png，所以先備份舊圖；**不論成功、出錯或中斷，
  最後一定把舊圖放回**——說明書成品不受影響，換圖一定經過人採用（--sync 只換人採用、雜湊相符的那一張）。
· 送給人審的是標註後的預覽（和說明書成品一樣的樣子），並附新舊標註框數。
"""
import argparse
import base64
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time

from PIL import Image, ImageChops

TOL = 16          # 單一通道差超過這個值才算不同（只當參考：沒有自動確認）
PREVIEW_W = 1200  # 送到主控台的預覽圖寬度
BATCH = 20        # 每次送回幾張（主控台上限也是 20）
WRITE_WORDS = ('確認', '送出', '付款', '結帳', '匯入', '上傳', '加入', '建立', '儲存', '核准', '入帳', '開立', '寄出',
               '刪除', '取消', '捐款', '報名', 'submit', 'confirm', 'save', 'action_', 'validate', 'post')


def diff_ratio(a_path, b_path):
    a, b = Image.open(a_path).convert('RGB'), Image.open(b_path).convert('RGB')
    if a.size != b.size:
        return 1.0
    d = ImageChops.difference(a, b).convert('L').point(lambda v: 255 if v > TOL else 0)
    return d.histogram()[255] / float(a.size[0] * a.size[1])


def file_sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()[:24]


def boxes_count(path):
    try:
        return len(json.load(open(path, encoding='utf-8')))
    except (OSError, ValueError):
        return None


def annotated_b64(root, png, boxes):
    """和說明書成品一樣的標註預覽（tools/annotate.py），縮成 PREVIEW_W 寬的 JPEG。"""
    sys.path.insert(0, os.path.join(root, 'tools'))
    tmp = png + '.preview.png'
    try:
        from annotate import annotate
        annotate(png, tmp, json.load(open(boxes)) if boxes and os.path.exists(boxes) else [])
        im = Image.open(tmp).convert('RGB')
    except Exception:  # noqa: BLE001 — 標註失敗就用原圖
        im = Image.open(png).convert('RGB')
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    if im.width > PREVIEW_W:
        im = im.resize((PREVIEW_W, round(im.height * PREVIEW_W / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=72, optimize=True)
    return base64.b64encode(buf.getvalue()).decode('ascii')


def writes_demo(job):
    """截圖工作會不會寫入示範站（重拍會累積資料、畫面越來越不同）。"""
    for a in job.get('actions') or []:
        text = json.dumps(a, ensure_ascii=False).lower()
        if ('click' in a or 'clickText' in a or 'press' in a or 'upload' in a) and any(w in text for w in WRITE_WORDS):
            return True
    return False


def rpc():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import rpc as r
    return r


def check_demo_host(root, import_id):
    """說明書目錄的截圖工具拍的站，要和主控台登記的實拍示範站相同（配錯目錄就停）。"""
    r = rpc()
    rows = r.ro('corpaas.knowledge.manual_import', 'read', [import_id], fields=['name', 'demo_host'])
    if not rows:
        sys.exit('找不到人工說明書 %s' % import_id)
    host = rows[0]['demo_host'] or ''
    src = open(os.path.join(root, 'tools', 'shoot.js'), encoding='utf-8').read()
    m = re.search(r"https://([a-z0-9.\-]+)", src)
    if host and (not m or m.group(1) != host):
        sys.exit('說明書目錄的截圖工具拍的是 %s，主控台登記的是 %s（%s）：目錄或 --import-id 配錯了'
                 % (m.group(1) if m else '?', host, rows[0]['name']))
    return rows[0]['name']


def reshoot(root, shots, out_dir, include_writes=False):
    shots_dir = os.path.join(root, 'shots')
    for d in ('old', 'new'):
        os.makedirs(os.path.join(out_dir, d), exist_ok=True)
    jobs, results, backed = [], [], []
    for s in shots:
        try:
            job = json.loads(s['job_json'] or '{}')
        except ValueError:
            job = {}
        if not job.get('url'):
            results.append({'name': s['name'], 'ok': False, 'error': '沒有截圖工作（無法重拍）'})
            continue
        if writes_demo(job) and not include_writes:
            results.append({'name': s['name'], 'ok': False,
                            'error': '截圖工作會寫入示範站，預設不重拍：要人工重拍（或確認可重複後加 --include-writes）'})
            continue
        job['name'] = s['name']
        jobs.append(job)
    try:
        for job in jobs:   # 備份舊圖
            for ext in ('.png', '.boxes.json'):
                src = os.path.join(shots_dir, job['name'] + ext)
                if os.path.exists(src):
                    shutil.copy2(src, os.path.join(out_dir, 'old', job['name'] + ext))
            backed.append(job['name'])
        if jobs:
            jf = os.path.join(out_dir, 'jobs.json')
            json.dump(jobs, open(jf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            proc = subprocess.run(['node', os.path.join(root, 'tools', 'shoot.js'), jf],
                                  cwd=os.path.join(root, 'tools'), capture_output=True, text=True, timeout=60 * 60)
            open(os.path.join(out_dir, 'shoot.log'), 'w', encoding='utf-8').write(
                (proc.stdout or '') + (proc.stderr or ''))
        for job in jobs:   # 新圖移走
            n = job['name']
            new_png, old_png = os.path.join(shots_dir, n + '.png'), os.path.join(out_dir, 'old', n + '.png')
            fresh = os.path.exists(new_png) and (
                not os.path.exists(old_png) or os.path.getmtime(new_png) > os.path.getmtime(old_png) + 1)
            if fresh:
                for ext in ('.png', '.boxes.json'):
                    p = os.path.join(shots_dir, n + ext)
                    if os.path.exists(p):
                        shutil.copy2(p, os.path.join(out_dir, 'new', n + ext))
    finally:
        # ★ 不論成功、出錯或中斷，舊圖一定放回（審查）；沒有舊圖的（第一次拍）把新拍的移除
        for n in backed:
            for ext in ('.png', '.boxes.json'):
                old = os.path.join(out_dir, 'old', n + ext)
                cur = os.path.join(shots_dir, n + ext)
                if os.path.exists(old):
                    shutil.copy2(old, cur)
                elif os.path.exists(cur):
                    os.remove(cur)
    batch = os.path.basename(out_dir)
    for job in jobs:
        n = job['name']
        new_png, old_png = os.path.join(out_dir, 'new', n + '.png'), os.path.join(out_dir, 'old', n + '.png')
        if not os.path.exists(new_png):
            results.append({'name': n, 'ok': False, 'error': '截圖工具沒有產出新圖（看 %s/shoot.log）' % out_dir})
            continue
        try:
            r = {'name': n, 'ok': True, 'batch': batch, 'new_sha': file_sha(new_png),
                 'new_b64': annotated_b64(root, new_png, os.path.join(out_dir, 'new', n + '.boxes.json')),
                 'boxes_new': boxes_count(os.path.join(out_dir, 'new', n + '.boxes.json'))}
            if os.path.exists(old_png):
                r['diff_ratio'] = round(diff_ratio(old_png, new_png), 5)
                r['prev_b64'] = annotated_b64(root, old_png, os.path.join(out_dir, 'old', n + '.boxes.json'))
                r['boxes_old'] = boxes_count(os.path.join(out_dir, 'old', n + '.boxes.json'))
            else:
                r['diff_ratio'] = 1.0
        except Exception as e:  # noqa: BLE001 — 一張壞圖不影響其他
            r = {'name': n, 'ok': False, 'error': '比對失敗：%s' % e}
        results.append(r)
    return results


def send(import_id, results):
    r = rpc()
    total = {}
    for i in range(0, len(results), BATCH):
        res = r.rw('corpaas.knowledge.manual_import', 'submit_reshoot', import_id, results[i:i + BATCH])
        for k, v in res.items():
            if isinstance(v, int):
                total[k] = total.get(k, 0) + v
        print('  已送 %d/%d' % (min(i + BATCH, len(results)), len(results)))
    return total


def sync(root, import_id):
    """把人採用的新圖換進說明書：只換主控台記錄的那一批、檔案雜湊相符的；重新標註（bake.py）、重組成品（build.py）。"""
    r = rpc()
    targets = r.rw('corpaas.knowledge.manual_import', 'sync_targets', import_id)
    if not targets:
        print('沒有待同步的截圖')
        return
    done = []
    for t in targets:
        src = os.path.join(root, 'reshoot', t['batch'] or '-', 'new')
        png = os.path.join(src, t['name'] + '.png')
        if not t['batch'] or not os.path.exists(png):
            print('找不到 %s 採用的那一張（批次 %s）：要在當初重拍的這台電腦上同步，略過' % (t['name'], t['batch'] or '-'))
            continue
        if t['sha'] and file_sha(png) != t['sha']:
            print('%s 的檔案和採用的那一張不同（雜湊不符），略過' % t['name'])
            continue
        for ext in ('.png', '.boxes.json'):
            if os.path.exists(os.path.join(src, t['name'] + ext)):
                shutil.copy2(os.path.join(src, t['name'] + ext), os.path.join(root, 'shots', t['name'] + ext))
        done.append(t['name'])
    if not done:
        return
    subprocess.run([sys.executable, os.path.join(root, 'tools', 'bake.py')] + done, check=True)
    subprocess.run([sys.executable, os.path.join(root, 'build.py')], cwd=root, check=True)
    print('已換圖並重組成品：%s（artifact 要另外重新發布）' % '、'.join(done))
    print('回報主控台：%s 張' % r.rw('corpaas.knowledge.manual_import', 'mark_synced', import_id, done))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('root')
    ap.add_argument('--import-id', type=int, required=True)
    ap.add_argument('--only', help='只重拍這幾張（逗號分隔，仍限待重拍的）')
    ap.add_argument('--include-writes', action='store_true', help='會寫入示範站的截圖工作也重拍')
    ap.add_argument('--apply', action='store_true', help='結果送回 admin.corpaas.com（正式機）')
    ap.add_argument('--resend', help='重送某次重拍的結果（reshoot/<時間> 目錄）')
    ap.add_argument('--sync', action='store_true', help='把人採用的新圖換進說明書（寫入正式機：清待同步）')
    args = ap.parse_args()
    root = os.path.expanduser(args.root)
    name = check_demo_host(root, args.import_id)
    if args.sync:
        sync(root, args.import_id)
        return
    if args.resend:
        d = os.path.join(root, args.resend) if not os.path.isabs(args.resend) else args.resend
        results = json.load(open(os.path.join(d, 'results_full.json'), encoding='utf-8'))
        print('重送 %d 張：%s' % (len(results), json.dumps(send(args.import_id, results), ensure_ascii=False)))
        return
    shots = rpc().ro('corpaas.knowledge.manual_import.shot', 'search_read',
                     [('import_id', '=', args.import_id), ('state', '=', 'stale'), ('needs_fix', '=', False)],
                     fields=['name', 'job_json'])
    if args.only:
        want = set(args.only.split(','))
        shots = [s for s in shots if s['name'] in want]
    if not shots:
        print('%s：沒有待重拍的截圖' % name)
        return
    out_dir = os.path.join(root, 'reshoot', time.strftime('%Y%m%d-%H%M%S'))
    print('%s：重拍 %d 張 → %s' % (name, len(shots), out_dir))
    results = reshoot(root, shots, out_dir, include_writes=args.include_writes)
    json.dump(results, open(os.path.join(out_dir, 'results_full.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    for r in results:
        print('%-28s %s' % (r['name'], ('差異 %.2f%%' % (r['diff_ratio'] * 100)) if r['ok'] else '失敗：' + r['error']))
    if not args.apply:
        print('（只列結果，沒有送回；要送回加 --apply，或之後用 --resend %s）' % os.path.relpath(out_dir, root))
        return
    print('主控台：%s' % json.dumps(send(args.import_id, results), ensure_ascii=False))


if __name__ == '__main__':
    main()
