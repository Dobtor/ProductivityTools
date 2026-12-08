#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""維護模式第 3 步：重拍人工說明書「待重拍」的截圖（Knowledge D-KN-155）。

  python3 manual_reshoot.py ~/donation_manual_build --import-id 1              # 重拍、比對，只列結果
  python3 manual_reshoot.py ~/donation_manual_build --import-id 1 --apply      # 結果送回 admin.corpaas.com（正式機）
  python3 manual_reshoot.py ~/donation_manual_build --import-id 1 --sync       # 把人採用的新圖換進說明書、重新標註組成品

重拍：照原截圖工作，用說明書目錄的 tools/shoot.js 在實拍示範站拍（沿用 tools/.auth_<who>.json 的已登入工作階段；
密碼一律由使用者在 tools/login.js 自己輸入）。shoot.js 會直接寫 shots/<名稱>.png，所以先備份舊圖，
拍完把新圖移到 reshoot/<時間>/new/、舊圖放回原位——說明書成品不受影響，換圖一定經過人採用（--sync）。
"""
import argparse
import base64
import io
import json
import os
import shutil
import subprocess
import sys
import time

from PIL import Image, ImageChops

TOL = 16          # 單一通道差超過這個值才算不同（抗鋸齒、字型微差）
PREVIEW_W = 1200  # 送到主控台的預覽圖寬度


def diff_ratio(a_path, b_path):
    """兩張圖不同像素的比例；尺寸不同（版面變了）回 1.0。"""
    a, b = Image.open(a_path).convert('RGB'), Image.open(b_path).convert('RGB')
    if a.size != b.size:
        return 1.0
    d = ImageChops.difference(a, b).convert('L').point(lambda v: 255 if v > TOL else 0)
    hist = d.histogram()
    return hist[255] / float(a.size[0] * a.size[1])


def preview_b64(path):
    im = Image.open(path).convert('RGB')
    if im.width > PREVIEW_W:
        im = im.resize((PREVIEW_W, round(im.height * PREVIEW_W / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=72, optimize=True)
    return base64.b64encode(buf.getvalue()).decode('ascii')


def stale_shots(import_id, states=('stale',)):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rpc import ro
    return ro('corpaas.knowledge.manual_import.shot', 'search_read',
              [('import_id', '=', import_id), ('state', 'in', list(states))],
              fields=['name', 'job_json', 'sync_pending', 'state'])


def reshoot(root, shots, out_dir):
    shots_dir = os.path.join(root, 'shots')
    os.makedirs(os.path.join(out_dir, 'old'), exist_ok=True)
    os.makedirs(os.path.join(out_dir, 'new'), exist_ok=True)
    jobs, results = [], []
    for s in shots:
        try:
            job = json.loads(s['job_json'] or '{}')
        except ValueError:
            job = {}
        if not job.get('url'):
            results.append({'name': s['name'], 'ok': False, 'error': '沒有截圖工作（無法重拍）'})
            continue
        job['name'] = s['name']
        jobs.append(job)
        for ext in ('.png', '.boxes.json'):   # 備份舊圖
            src = os.path.join(shots_dir, s['name'] + ext)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(out_dir, 'old', s['name'] + ext))
    if jobs:
        jf = os.path.join(out_dir, 'jobs.json')
        json.dump(jobs, open(jf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        proc = subprocess.run(['node', os.path.join(root, 'tools', 'shoot.js'), jf], cwd=os.path.join(root, 'tools'),
                              capture_output=True, text=True, timeout=60 * 60)
        log = (proc.stdout or '') + (proc.stderr or '')
        open(os.path.join(out_dir, 'shoot.log'), 'w', encoding='utf-8').write(log)
    for job in jobs:
        n = job['name']
        new_png, old_png = os.path.join(shots_dir, n + '.png'), os.path.join(out_dir, 'old', n + '.png')
        new_mtime = os.path.getmtime(new_png) if os.path.exists(new_png) else 0
        old_mtime = os.path.getmtime(old_png) if os.path.exists(old_png) else 0
        fresh = os.path.exists(new_png) and (not os.path.exists(old_png) or new_mtime > old_mtime + 1)
        if fresh:   # 新圖移走
            for ext in ('.png', '.boxes.json'):
                p = os.path.join(shots_dir, n + ext)
                if os.path.exists(p):
                    shutil.copy2(p, os.path.join(out_dir, 'new', n + ext))
        for ext in ('.png', '.boxes.json'):   # 舊圖放回（說明書不受影響）
            p = os.path.join(out_dir, 'old', n + ext)
            if os.path.exists(p):
                shutil.copy2(p, os.path.join(shots_dir, n + ext))
        if not fresh:
            results.append({'name': n, 'ok': False, 'error': '截圖工具沒有產出新圖（看 %s/shoot.log）' % out_dir})
            continue
        r = {'name': n, 'ok': True, 'new_b64': preview_b64(os.path.join(out_dir, 'new', n + '.png'))}
        if os.path.exists(old_png):
            r['diff_ratio'] = round(diff_ratio(old_png, os.path.join(out_dir, 'new', n + '.png')), 5)
            r['prev_b64'] = preview_b64(old_png)
        else:
            r['diff_ratio'] = 1.0
        results.append(r)
    return results


def sync(root, import_id):
    """把人採用的新圖換進說明書：找最近一次重拍的新圖 → shots/、重新標註（bake.py）、重組成品（build.py）。"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rpc import ro, rw
    rows = ro('corpaas.knowledge.manual_import.shot', 'search_read',
              [('import_id', '=', import_id), ('sync_pending', '=', True)], fields=['name'])
    names = [r['name'] for r in rows]
    if not names:
        print('沒有待同步的截圖')
        return
    base = os.path.join(root, 'reshoot')
    runs = sorted(os.listdir(base), reverse=True) if os.path.isdir(base) else []
    done = []
    for n in names:
        src = next((os.path.join(base, d, 'new') for d in runs
                    if os.path.exists(os.path.join(base, d, 'new', n + '.png'))), None)
        if not src:
            print('找不到 %s 的重拍新圖，略過' % n)
            continue
        for ext in ('.png', '.boxes.json'):
            if os.path.exists(os.path.join(src, n + ext)):
                shutil.copy2(os.path.join(src, n + ext), os.path.join(root, 'shots', n + ext))
        done.append(n)
    if not done:
        return
    subprocess.run([sys.executable, os.path.join(root, 'tools', 'bake.py')] + done, check=True)
    subprocess.run([sys.executable, os.path.join(root, 'build.py')], cwd=root, check=True)
    print('已換圖並重組成品：%s（artifact 要另外重新發布）' % '、'.join(done))
    print('回報主控台：%s 張' % rw('corpaas.knowledge.manual_import', 'mark_synced', import_id, done))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('root')
    ap.add_argument('--import-id', type=int, required=True)
    ap.add_argument('--only', help='只重拍這幾張（逗號分隔）')
    ap.add_argument('--apply', action='store_true', help='結果送回 admin.corpaas.com（正式機）')
    ap.add_argument('--sync', action='store_true', help='把人採用的新圖換進說明書（寫入正式機：清待同步）')
    args = ap.parse_args()
    root = os.path.expanduser(args.root)
    if args.sync:
        sync(root, args.import_id)
        return
    shots = stale_shots(args.import_id)
    if args.only:
        want = set(args.only.split(','))
        shots = [s for s in shots if s['name'] in want]
    if not shots:
        print('沒有待重拍的截圖')
        return
    out_dir = os.path.join(root, 'reshoot', time.strftime('%Y%m%d-%H%M%S'))
    print('重拍 %d 張 → %s' % (len(shots), out_dir))
    results = reshoot(root, shots, out_dir)
    json.dump([{k: v for k, v in r.items() if not k.endswith('_b64')} for r in results],
              open(os.path.join(out_dir, 'results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for r in results:
        print('%-28s %s' % (r['name'], ('差異 %.2f%%' % (r['diff_ratio'] * 100)) if r['ok'] else '失敗：' + r['error']))
    if not args.apply:
        print('（只列結果，沒有送回；要送回加 --apply）')
        return
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rpc import rw
    print('主控台：%s' % json.dumps(rw('corpaas.knowledge.manual_import', 'submit_reshoot', args.import_id, results),
                                    ensure_ascii=False))


if __name__ == '__main__':
    main()
