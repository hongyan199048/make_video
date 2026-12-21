#!/usr/bin/env python3
"""更新本期工作台 分镜.html 和 分镜.md。改了 shots.py、文案.md、封面或 节目规划.md 都再跑一次。一般不用改这个文件。"""
from pathlib import Path
import runpy
import sys

import build

sys.path.insert(0, str(build.engine.parent))
runpy.run_path(str(build.engine.parent / 'storyboard.py'), init_globals=dict(build=build, HERE=Path(__file__).resolve().parent), run_name='__main__')
