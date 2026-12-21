#!/usr/bin/env python3
"""国内平台发前审核的第一步：从本期 文案.md + 剪辑/shots.py 的 SHOTS 取中文文字，交给 xhs-check 的规则扫一遍。

用法：python3 xhs_check.py 工作目录/项目/<期名> [--srt 成片原声转写.srt] [--commercial-mode pugongying]
国内平台用同一套文案，只按小红书的规则查。退出码：0 通过，10 要人看，20 必须改。
第二步（AI 对照上下文判断）照 ../xhs-check/references/semantic-review-rubric.md。
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFLIGHT = ROOT / 'xhs-check/scripts/preflight_check.py'
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / 'scripts'))
import check_copy  # noqa: E402


def ts(t):
    return '%02d:%02d:%02d,%03d' % (t // 3600, t // 60 % 60, t % 60, round(t % 1 * 1000))


def shots_srt(shots):
    """字幕、标签、要讲的点都算进去，同一镜里重复的只留一遍。"""
    out, t = [], 0.0
    for i, s in enumerate(shots, 1):
        texts = [s.get('sub', '')] + list((s.get('label') or [[]])[0]) + list(s.get('say') or [])
        line = ' '.join(dict.fromkeys(x for x in texts if x))
        out.append('%d\n%s --> %s\n%s\n' % (i, ts(t), ts(t + s['dur']), line))
        t += s['dur']
    return '\n'.join(out)


def preflight(title, desc, tags, srt_text, extra=()):
    with tempfile.TemporaryDirectory() as d:
        srt = Path(d) / 'x.srt'
        srt.write_text(srt_text, encoding='utf-8')
        return subprocess.run([sys.executable, '-B', str(PREFLIGHT), '--platform', 'xhs', '--title', title, '--desc', desc,
                               '--tags', tags, '--srt', str(srt), *extra], capture_output=True, text=True)


def copy_fields(project):
    text = (project / '文案.md').read_text(encoding='utf-8')
    f = check_copy.parse_fields(check_copy.split_sections(text).get('中文版', []))
    missing = [k for k in ('标题', '简介', '话题') if not f.get(k)]
    if missing:
        sys.exit('文案.md 中文版缺：' + '、'.join(missing))
    return f['标题'], f['简介'], f['话题']


def selftest():
    srt = shots_srt([dict(dur=2.0, sub='今天装外壳', say=['今天装外壳'])])
    assert srt.count('今天装外壳') == 1
    assert preflight('装外壳', '自己装了一套', '#硬件', srt).returncode == 0
    assert preflight('装外壳', '想要的加我微信购买', '#硬件', srt).returncode == 20
    assert preflight('装外壳', '', '', shots_srt([dict(dur=2.0, sub='用豆包写的')])).returncode == 10
    print('SELFTEST OK')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('project', nargs='?')
    p.add_argument('--srt', help='成片原声的转写，跟画面文字一起查')
    p.add_argument('--selftest', action='store_true')
    a, extra = p.parse_known_args()
    if a.selftest:
        return selftest()
    if not a.project:
        p.error('缺项目目录')
    project = Path(a.project).resolve()
    sys.path.insert(0, str(project / '剪辑'))
    import build
    srt = shots_srt(build.SHOTS)
    if a.srt:
        srt += '\n' + Path(a.srt).read_text(encoding='utf-8')
    r = preflight(*copy_fields(project), srt, extra)
    print(r.stdout + r.stderr)
    return r.returncode


if __name__ == '__main__':
    sys.exit(main())
