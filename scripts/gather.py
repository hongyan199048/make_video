#!/usr/bin/env python3
"""把开发记录、笔记、git 提交合成一份带行号的素材包，文案里的每个数字都要能在里面找到。

  python3 gather.py 工作目录/项目/01_xxx --files 笔记.md 测试记录.md --repo ~/code/myproject --since 2026-01-01

输出 项目/01_xxx/素材/素材包.md，每行带 Lnnn: 前缀。对仓库只读（只跑 git log）。
"""
import argparse
import datetime
import subprocess
import sys
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('project')
    p.add_argument('--files', nargs='*', default=[])
    p.add_argument('--repo', nargs='*', default=[])
    p.add_argument('--since')
    a = p.parse_args()
    if not a.files and not a.repo:
        p.error('--files 和 --repo 至少给一个')
    ep = Path(a.project).expanduser()
    if not (ep / '文案.md').exists():
        sys.exit('%s 不是某一期的目录（里面没有 文案.md）' % ep)
    rows = []
    for f in a.files:
        f = Path(f).expanduser()
        rows += ['## %s' % f.name] + ['%s  ← %s:%d' % (x.rstrip(), f.name, i) if x.strip() else ''
                                      for i, x in enumerate(f.read_text(encoding='utf-8', errors='replace').splitlines(), 1)]
    for r in a.repo:
        r = Path(r).expanduser()
        cmd = ['git', '-C', str(r), 'log', '--date=short', '--pretty=format:%ad  %h  %s'] + (['--since=' + a.since] if a.since else [])
        q = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
        if q.returncode:
            sys.exit('git log 失败（%s）：%s' % (r, q.stderr.strip()))
        rows += ['## git 提交：%s' % r.name] + q.stdout.splitlines()
    out = ep / '素材' / '素材包.md'
    out.parent.mkdir(exist_ok=True)
    out.write_text('\n'.join(['# 素材包（%s 生成，不要手改）' % datetime.date.today(), ''] + ['L%03d: %s' % (i, x) for i, x in enumerate(rows, 1)]) + '\n',
                   encoding='utf-8')
    print('%s：%d 行' % (out, len(rows)))


if __name__ == '__main__':
    main()
