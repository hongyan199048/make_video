#!/usr/bin/env python3
"""本期剪辑入口，一般不用改。镜头和声音都写在 shots.py，剪辑引擎在 make-video skill 的 editor/ 里。

  python3 build.py --selftest     冒烟测试：自己造测试素材，不需要真素材。第一次用先跑这个
  python3 build.py --plan         只打印镜头表和缺哪些素材，不渲染
  PREVIEW=1 python3 build.py      粗剪，横版和竖版
  python3 build.py                正式，国内双语横版和竖版（中文大在上）
  EN=1 python3 build.py           正式，海外双语横版和竖版（英文大在上）
Windows 的 PowerShell 里环境变量这样写：$env:PREVIEW=1; python build.py

渲染结果和中间文件在 ~/.cache/make-video/，MAKE_VIDEO_CACHE 换位置；FFMPEG / FFPROBE 换程序路径。
"""
from pathlib import Path
import os
import runpy
import sys

HERE = Path(__file__).resolve().parent
marker = HERE.parents[2] / '.make-video'      # new.py 记下的 skill 位置
skill = Path(marker.read_text(encoding='utf-8').strip()) if marker.is_file() else Path.home() / '.claude/skills/make-video'
engine = Path(os.environ.get('MAKE_VIDEO_EDITOR') or skill / 'editor') / 'v2.py'
if not engine.is_file():
    sys.exit('找不到剪辑引擎 %s。skill 换过位置的话，重跑一次：python3 <skill>/scripts/new.py --workspace %s' % (engine, HERE.parents[2]))
config = Path(os.environ.get('MAKE_VIDEO_SHOTS') or HERE / 'shots.py').resolve()
# 独立命名空间让机检、分镜导出和命令行共享同一份镜头数据。
api = runpy.run_path(str(engine), init_globals=dict(CFG=runpy.run_path(str(config)), CONFIG=config, PROJECT=HERE.parent),
                     run_name='__main__' if __name__ == '__main__' else 'make_video_editor')
globals().update({k: v for k, v in api.items() if not k.startswith('_')})
