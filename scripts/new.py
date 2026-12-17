#!/usr/bin/env python3
"""建工作目录和新一期。已有的文件一律不覆盖。

  python3 new.py --workspace ~/我的视频          第一次用：建工作目录（规范、偏好、经验、字体）
  python3 new.py ~/我的视频 01_第一块电路板      开新一期：工作目录/项目/01_第一块电路板/
"""
import shutil
import sys
from pathlib import Path

TPL = Path(__file__).resolve().parent.parent / 'templates'


def put(src, dst):
    for f in sorted(src.rglob('*')):
        if f.is_dir() or '__pycache__' in f.parts:
            continue
        to = dst / f.relative_to(src)
        if to.exists():
            print('已有，没动：%s' % to)
            continue
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, to)


def main(a):
    if len(a) == 2 and a[0] == '--workspace':
        ws = Path(a[1]).expanduser().resolve()
        put(TPL / 'workspace', ws)
        (ws / '项目').mkdir(exist_ok=True)
        print('工作目录建好了：%s' % ws)
    elif len(a) == 2 and not a[0].startswith('-'):
        ws, name = Path(a[0]).expanduser().resolve(), a[1]
        if not (ws / '规范/文案规范.md').exists():
            sys.exit('%s 不是工作目录，先跑：python3 new.py --workspace %s' % (ws, ws))
        if '/' in name or '\\' in name or name.startswith('.'):
            sys.exit('期名里不要带斜杠或以点开头：%s' % name)
        ep = ws / '项目' / name
        put(TPL / 'episode', ep)
        for d in ('素材/实拍', '素材/录屏', '素材/口播', '素材/音乐', '图片/封面方案', '图片/封面', '成片', '发布'):
            (ep / d).mkdir(parents=True, exist_ok=True)
        print('新一期建好了：%s' % ep)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
