# -*- coding: utf-8 -*-
"""Agent 專用：一律以 M24VC-Agent 推送與開草稿 PR，提交作者為維護者。

python tools/agent.py start <名稱> <工作>          從最新 main 建立獨立工作資料夾
python tools/agent.py save -m "說明"               檢查、提交並推送目前分支
python tools/agent.py pr -t "標題" -F <說明檔>      開草稿 PR；已有 PR 時不重複建立
python tools/agent.py status                       目前分支與 PR 狀態

除 start 外，都在 start 建立的資料夾裡執行。
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO, BOT = 'M24VC/daochu', 'M24VC-Agent'
AUTHOR = ('M24VC', '104404784+M24VC@users.noreply.github.com')
TRAILER = 'Co-authored-by: M24VC-Agent <374228282+M24VC-Agent@users.noreply.github.com>'
ENV = {k: v for k, v in os.environ.items()
       if k.upper() not in ('GH_TOKEN', 'GITHUB_TOKEN', 'DAOCHU_RELEASE')
       and not (k.lower().endswith('_proxy') and '127.0.0.1:9' in v)}
ENV.update(GH_CONFIG_DIR=str(Path.home() / '.daochu-bot'), GIT_TERMINAL_PROMPT='0',
           GIT_AUTHOR_NAME=AUTHOR[0], GIT_AUTHOR_EMAIL=AUTHOR[1],
           GIT_COMMITTER_NAME=AUTHOR[0], GIT_COMMITTER_EMAIL=AUTHOR[1])


def run(*cmd):
    r = subprocess.run(cmd, cwd=ROOT, env=ENV, capture_output=True)
    if r.returncode:
        sys.exit('%s 失敗：%s' % (' '.join(cmd[:3]), (r.stderr or r.stdout).decode('utf-8', 'replace')))
    return r.stdout.decode('utf-8', 'replace').strip()


def git(*args):
    # 清掉系統的憑證設定，避免用到維護者的登入
    return run('git', '-c', 'core.quotepath=false', '-c', 'core.hooksPath=.githooks', '-c', 'credential.helper=',
               '-c', 'credential.helper=!gh auth git-credential', *args)


def login():
    name = run('gh', 'api', 'user', '--jq', '.login')
    if name != BOT:
        sys.exit('目前登入的是 %s，不是 %s，已停止' % (name, BOT))


def branch():
    name = git('branch', '--show-current')
    if not re.fullmatch(r'agent/[a-z0-9-]+/[a-z0-9-]+', name):
        sys.exit('目前分支是 %s，請先用 start 建立工作資料夾' % (name or '無'))
    return name


def open_prs():
    return json.loads(run('gh', 'pr', 'list', '-R', REPO, '--state', 'open', '--limit', '100',
                          '--json', 'number,url,headRefName,isDraft'))


def start(a):
    ref = 'agent/%s/%s' % (a.agent, a.task)
    if not re.fullmatch(r'agent/[a-z0-9-]+/[a-z0-9-]+', ref):
        sys.exit('名稱與工作只能用小寫英文、數字和連字號')
    login()
    busy = [p['url'] for p in open_prs() if p['headRefName'].startswith('agent/%s/' % a.agent)]
    if busy:
        sys.exit('這個 agent 已有未完成的 PR，先處理完：' + busy[0])
    git('fetch', '-q', 'origin', 'main')
    folder = ROOT.parent / 'daochu-work' / a.agent / a.task
    git('worktree', 'add', '-q', '-b', ref, str(folder), 'origin/main')
    print('工作資料夾：', folder)


def save(a):
    ref = branch()
    login()
    git('add', '-A')
    if git('diff', '--cached', '--name-only'):
        r = subprocess.run([sys.executable, '-B', 'tools/check.py'], cwd=ROOT, env=ENV, capture_output=True)
        if r.returncode:
            sys.exit('檢查未通過，未提交：\n' + r.stdout.decode('utf-8', 'replace'))
        git('commit', '-q', '-m', a.message, '-m', TRAILER)
    git('push', '-q', 'origin', 'HEAD:refs/heads/' + ref)
    print('已推送', ref, git('rev-parse', '--short', 'HEAD'))


def pr(a):
    ref = branch()
    login()
    found = [p['url'] for p in open_prs() if p['headRefName'] == ref]
    if found:
        return print('PR 已存在：', found[0])
    print('草稿 PR 已建立：', run('gh', 'pr', 'create', '-R', REPO, '--draft', '--base', 'main', '--head', ref,
                             '--title', a.title, '--body-file', str(Path(a.file).resolve())))


def status(a):
    print('帳號', run('gh', 'api', 'user', '--jq', '.login'), '分支', git('branch', '--show-current'))
    print(git('status', '--short') or '沒有未提交的修改')
    for p in open_prs():
        print(p['url'], p['headRefName'], '草稿' if p['isDraft'] else '待審查')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(required=True)
    for fn in (start, save, pr, status):
        q = s.add_parser(fn.__name__)
        q.set_defaults(fn=fn)
        if fn is start:
            q.add_argument('agent')
            q.add_argument('task')
        if fn is save:
            q.add_argument('-m', '--message', required=True)
        if fn is pr:
            q.add_argument('-t', '--title', required=True)
            q.add_argument('-F', '--file', required=True)
    args = p.parse_args()
    args.fn(args)
