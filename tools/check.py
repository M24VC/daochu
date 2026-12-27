# -*- coding: utf-8 -*-
"""公開庫檢查。python tools/check.py [--base <commit>] [--branch <分支>]"""
import argparse
import json
import re
import subprocess
import sys

MAX_BYTES = 1 << 20
MAX_FILES, MAX_LINES = 40, 1500
UNCOUNTED = re.compile(r'(^|/)package-lock\.json$|^landscape/sample/')
PROTECTED = re.compile(r'^(\.github/|\.githooks/|tools/(check|agent|smoke)\.py$|AGENTS\.md$|LICENSE$|DATA_LICENSES\.md$)')
ALLOWED = re.compile(
    r'\.(py|ts|js|mjs|json|html|css|md|yml|yaml|txt|csv)$|(^|/)(LICENSE|CODEOWNERS|\.gitignore|\.gitattributes)$'
    r'|^\.githooks/|^docs/images/[^/]+\.(jpg|png|webp)$|^landscape/sample/region/[^/]+\.bin$|^landscape/sample/shared/[^/]+\.(glb|webp)$'
    r'|^terrain/reference/egm2008_25min_taiwan\.npz$')
BANNED_PATH = re.compile(r'military|streetview|/work/|/out/', re.I)
CONTENT = {
    '疑似金鑰': re.compile(rb'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY'),
    '個人信箱': re.compile(rb'[\w.+-]+@(gmail|outlook|hotmail|yahoo|icloud)\.', re.I),
    '本機路徑': re.compile(rb'[A-Za-z]:[\\/]+(Users|\xe5\x8e\x9f\xe7\xa2\xbc)', re.I),
    '街景編號': re.compile(rb'pano_?id["\']?\s*[:=]\s*["\'][\w-]{16,}', re.I),
    '合併衝突標記': re.compile(rb'^(<{7} |>{7} )', re.M),
}


def git(*args):
    return subprocess.run(['git', '-c', 'core.quotepath=false', *args], check=True, capture_output=True).stdout


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--base')
    ap.add_argument('--branch', default='')
    ap.add_argument('--author', default='')
    a = ap.parse_args()
    errors = []
    names = [n for n in git('ls-files', '-z').decode('utf-8').split('\0') if n]
    for name in names:
        data = git('show', ':' + name)
        if len(data) > MAX_BYTES:
            errors.append(name + '：超過 1 MB')
        if not ALLOWED.search(name) or BANNED_PATH.search(name):
            errors.append(name + '：不允許的檔案')
        if name != 'tools/check.py':
            errors += ['%s：%s' % (name, k) for k, r in CONTENT.items() if r.search(data)]
        try:
            if name.endswith('.json'):
                json.loads(data)
            elif name.endswith('.py'):
                compile(data, name, 'exec')
        except (ValueError, SyntaxError) as e:
            errors.append('%s：無法解析（%s）' % (name, e))
    if a.base and (a.branch.startswith('agent/') or a.author == 'M24VC-Agent'):
        rows = [r.split('\t', 2) for r in git('diff', '--numstat', '--no-renames', a.base + '...HEAD').decode('utf-8').splitlines()]
        errors += [r[2] + '：agent 不可修改' for r in rows if PROTECTED.search(r[2])]
        counted = [r for r in rows if not UNCOUNTED.search(r[2])]
        lines = sum(int(x) for r in counted for x in r[:2] if x != '-')
        if len(counted) > MAX_FILES or lines > MAX_LINES:
            errors.append('PR 太大：%d 個檔案、%d 行，請拆開' % (len(counted), lines))
    print('\n'.join(errors))
    print('檢查 %d 個檔案，%d 個問題' % (len(names), len(errors)))
    return bool(errors)


if __name__ == '__main__':
    sys.exit(main())
