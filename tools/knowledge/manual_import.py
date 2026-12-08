#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""維護模式：把人工說明書匯入方案知識（Knowledge D-KN-154）。

讀人工說明書的工作目錄（例如 ~/donation_manual_build）：
  chapters/<書>/ORDER          一行一個頁檔名（照順序）
  chapters/<書>/*.html         每頁原樣，用 {{IMG:名稱}} 標截圖
  tools/jobs_*.json            截圖工作（name、url、actions、boxes…；同名以修改時間較新的檔為準）
只匯入頁裡用到的截圖。網址是 /odoo/action-<數字> 的，先到實拍示範站把動作編號換成 xmlid
（用該目錄的 seed/q.js，只讀，走已登入的管理者工作階段）。

用法：
  python3 manual_import.py ~/donation_manual_build --book don --package 27 \
      --name "捐款與支持者經營 操作手冊" --source-url https://claude.ai/artifact/... \
      --demo-host demo-donation.corpaas.com            # 預設只列出摘要，不寫入
  python3 manual_import.py ... --apply                 # 寫入 admin.corpaas.com（正式機，請用 ! 執行）
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys

IMG_RE = re.compile(r"\{\{IMG:([A-Za-z0-9_\-]+)\}\}")
ACTION_NUM_RE = re.compile(r"^/odoo/action-(\d+)")


def load_pages(root, book):
    d = os.path.join(root, 'chapters', book)
    order = [ln.strip() for ln in open(os.path.join(d, 'ORDER'), encoding='utf-8') if ln.strip()]
    pages = []
    for i, fn in enumerate(order):
        html = open(os.path.join(d, fn), encoding='utf-8').read()
        pages.append({'code': os.path.splitext(fn)[0], 'html': html, 'sequence': (i + 1) * 10})
    return pages


def load_jobs(root, prefer=None):
    """同名截圖工作：預設以修改時間較新的檔為準；--prefer 檔名（可多個）優先。回傳 (jobs, 衝突清單)。"""
    jobs, src, conflicts = {}, {}, {}
    files = sorted(glob.glob(os.path.join(root, 'tools', 'jobs_*.json')), key=os.path.getmtime)
    prefer = [os.path.basename(p) for p in (prefer or [])]
    files.sort(key=lambda f: (os.path.basename(f) in prefer, prefer.index(os.path.basename(f))
                              if os.path.basename(f) in prefer else -1))
    for f in files:   # 後面的覆蓋前面的
        for j in json.load(open(f, encoding='utf-8')):
            n = j.get('name')
            if not n:
                continue
            if n in jobs and jobs[n].get('url') != j.get('url'):
                conflicts.setdefault(n, [src[n]]).append(os.path.basename(f))
            jobs[n], src[n] = j, os.path.basename(f)
    return jobs, {n: (v, src[n]) for n, v in conflicts.items()}


def resolve_actions(root, ids):
    """實拍示範站：動作編號 → (xmlid, 模型)。只讀（q.js 只允許讀取方法）。"""
    if not ids:
        return {}
    q = os.path.join(root, 'seed', 'q.js')
    arg = json.dumps(['ir.actions.act_window', 'read', [sorted(ids)], {'fields': ['xml_id', 'res_model']}])
    out = subprocess.run(['node', q, arg], capture_output=True, text=True, timeout=180)
    if out.returncode:
        sys.exit('查動作編號失敗：%s' % (out.stderr or out.stdout)[-500:])
    rows = json.loads(out.stdout.strip().splitlines()[-1])
    if isinstance(rows, dict):
        sys.exit('查動作編號失敗：%s' % rows)
    return {r['id']: (r.get('xml_id') or '', r.get('res_model') or '') for r in rows}


def build_bundle(args):
    root = os.path.expanduser(args.root)
    pages = load_pages(root, args.book)
    jobs, conflicts = load_jobs(root, args.prefer)
    used = []
    for p in pages:
        for n in IMG_RE.findall(p['html']):
            if n not in used:
                used.append(n)
    missing = [n for n in used if n not in jobs]
    nums = set()
    for n in used:
        m = ACTION_NUM_RE.match((jobs.get(n) or {}).get('url', ''))
        if m:
            nums.add(int(m.group(1)))
    acts = resolve_actions(root, nums) if not args.no_resolve else {}
    shots = []
    for n in used:
        j = jobs.get(n) or {}
        sh = {'name': n, 'url': j.get('url', ''), 'job': j}
        m = ACTION_NUM_RE.match(sh['url'])
        if m and int(m.group(1)) in acts:
            sh['action_xmlid'], sh['model'] = acts[int(m.group(1))]
        shots.append(sh)
    bundle = {'package_id': args.package, 'name': args.name, 'source_url': args.source_url,
              'demo_host': args.demo_host, 'pages': pages, 'shots': shots}
    return bundle, missing, conflicts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('root')
    ap.add_argument('--book', required=True)
    ap.add_argument('--package', type=int, required=True)
    ap.add_argument('--name', required=True)
    ap.add_argument('--source-url', default='')
    ap.add_argument('--demo-host', default='')
    ap.add_argument('--prefer', action='append', help='同名截圖工作衝突時優先用這個 jobs 檔（可多次）')
    ap.add_argument('--accept-conflicts', action='store_true', help='同名衝突照目前的選擇寫入')
    ap.add_argument('--no-resolve', action='store_true', help='不查實拍示範站（動作編號的截圖會對不到功能點）')
    ap.add_argument('--apply', action='store_true', help='寫入 admin.corpaas.com（正式機）')
    args = ap.parse_args()
    bundle, missing, conflicts = build_bundle(args)
    kinds = {}
    for s in bundle['shots']:
        k = 'action→xmlid' if s.get('action_xmlid') else ('action（未換）' if ACTION_NUM_RE.match(s['url'])
                                                         else s['url'].split('?')[0].split('/')[1] if s['url'] else '（無網址）')
        kinds[k] = kinds.get(k, 0) + 1
    print('頁 %d、截圖 %d；缺截圖工作 %d：%s' % (len(bundle['pages']), len(bundle['shots']), len(missing),
                                          '、'.join(missing[:10])))
    print('網址種類：%s' % json.dumps(kinds, ensure_ascii=False))
    used = {s['name'] for s in bundle['shots']}
    conflicts = {n: v for n, v in conflicts.items() if n in used}
    for n, (files, chosen) in sorted(conflicts.items()):
        print('同名截圖工作（網址不同）：%s 出現在 %s，目前用 %s' % (n, '、'.join(files), chosen))
    if not args.apply:
        print('（只列摘要，沒有寫入；要寫入加 --apply）')
        return
    if conflicts and not args.accept_conflicts:
        sys.exit('有同名截圖工作衝突：用 --prefer 指定優先的檔，或確認後加 --accept-conflicts')
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rpc import ro, rw
    pkg = ro('infrastructure.solution.package', 'read', [args.package], fields=['display_name'])
    print('寫入方案：%s' % (pkg[0]['display_name'] if pkg else '（找不到）'))
    if not pkg:
        sys.exit(1)
    res = rw('corpaas.knowledge.manual_import', 'import_bundle', bundle)
    print('匯入結果：%s' % json.dumps(res, ensure_ascii=False))


if __name__ == '__main__':
    main()
