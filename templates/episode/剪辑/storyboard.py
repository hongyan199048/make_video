#!/usr/bin/env python3
"""给作者看的唯一一个页面：分镜.html（单文件，图片内嵌，电脑/手机都能看）；另出 分镜.md 给机检用。
五个标签：中文版（文案 + 逐镜画面和脚本，横/竖切换）、English、封面、字幕效果、拍摄清单。
来源：build.py 的 SHOTS、文案.md、图片/封面*/、字幕试选/（build.py --sub-samples 出的）、节目规划.md 的「要拍的」那一节。改了任何一个都再跑一次。
段名取 build.py 的 SEGS，标题取 文案.md 第一行。"""
import base64
import html
import io
import re

from PIL import Image

import build
from pathlib import Path

HERE = Path(__file__).resolve().parent

SEGS = build.SEGS
CHAPTERS = {k: v[3] for k, v in SEGS.items()}       # 英文段名 / YouTube 章节名
PALETTE = ['#E4572E', '#7B5EA7', '#4C8C4A', '#5C6F82', '#3A6EA5', '#C9A400', '#2A9D8F']
COLORS = {k: PALETTE[i % len(PALETTE)] for i, k in enumerate(SEGS)}


def mmss(t):
    return '%d:%04.1f' % (t // 60, t % 60)


def chapters(shots):
    """YouTube 章节：每段一条；YouTube 要求每章 ≥10 秒，不足 10 秒的段和下一段合并。"""
    out = []
    for s, t in shots:
        if out and s['seg'] == out[-1][2]:
            continue
        if out and t - out[-1][0] < 10:
            out[-1] = (out[-1][0], out[-1][1] + ' / ' + CHAPTERS[s['seg']], s['seg'])
        else:
            out.append((t, CHAPTERS[s['seg']], s['seg']))
    if len(out) < 3 or shots[-1][1] + shots[-1][0]['dur'] - out[-1][0] < 10:
        return []          # YouTube 至少要 3 章、每章 ≥10 秒，短片不放章节
    return ['%02d:%02d %s' % (t // 60, t % 60, name) for t, name, _ in out]


def length(total):
    return ('%d 分 %.0f 秒' % (total // 60, total % 60)) if total >= 60 else '%.0f 秒' % total


def thumb(path, w=640):
    im = Image.open(path).convert('RGB')
    im.thumbnail((w, w))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=82)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()


def write_md(shots, total):
    L = ['# 脚本（由 build.py 镜头表导出：改脚本就改 SHOTS，再跑 python3 storyboard.py）', '',
         '> 时长是估计值，录完口播按真实时间回填。要讲的点 = 录口播用，不是逐字稿；标签 = 画面左上角黄底小卡；字幕 = 占位（录完换成口播原话）。']
    cur = None
    for s, t in shots:
        if s['seg'] != cur:
            cur = s['seg']
            L += ['', f'## 段 {cur} · {SEGS[cur][0]}', '', '| 镜 | 时间 | 时长 | 画面 | 要讲的点 | 标签 | 字幕 | English 字幕 |', '|---|---|---|---|---|---|---|---|']
        lab = ' / '.join(s['label'][0]) if s.get('label') else ''
        L.append(f"| {s['id']} | {mmss(t)} | {s['dur']:.1f}s | {s.get('note', '')} | {'；'.join(s.get('say') or ['（不说话，留原声）'])} | {lab} | {s.get('sub', '') or ('（不加字幕）' if 'sub' in s else '')} | {s.get('sub_en', '') or ('(no subtitle)' if 'sub_en' in s else '')} |")
    if chapters(shots):
        L += ['', '## YouTube 章节（自动算，成片后重跑一次）', ''] + ['- ' + c for c in chapters(shots)]
    L += ['', f'总长约 {length(total)}。']
    open(HERE / '分镜.md', 'w', encoding='utf-8').write('\n'.join(L) + '\n')


def grab(s, src, key):
    import subprocess, tempfile
    t0, mid = s.get('t0') or 0, s['dur'] / 2
    at = (t0 + s['t1']) / 2 if s.get('t1') is not None else t0 + mid
    vf = 'setpts=PTS+%.3f/TB,%s' % (mid, s.get(key) or 'null')   # crop 里的 t 是镜头内的时间
    with tempfile.NamedTemporaryFile(suffix='.jpg') as f:
        subprocess.run([build.FF, '-loglevel', 'error', '-y', '-ss', '%.3f' % at, '-i', str(src),
                        '-vf', vf, '-frames:v', '1', f.name], check=True)
        return thumb(f.name, 640 if key == 'crop_h' else 720)


def frame(s):
    """缩略画面：图片用真图；实拍有素材就抽一帧，没有就画一个示意框（标签/字幕位置和成片一致）。"""
    e = html.escape
    lab = ''
    if s.get('label'):
        lab = '<span class="chip">%s</span>' % e(' / '.join(s['label'][0]))
    sub = '<span class="sub">%s</span>' % e(s.get('sub', '')) if s.get('sub') else ''
    src = build.find_src(s['img'] if s['kind'] == 'chart' else s.get('src'))
    uri = vuri = None
    if s['kind'] == 'chart' and src:
        uri = thumb(src)
    elif src:   # 实拍到了：抽镜头正中间那一帧，按成片的 crop_h / crop_v 取景
        uri, vuri = grab(s, src, 'crop_h'), grab(s, src, 'crop_v')
    body = '<img src="%s" alt="">' % uri if uri else '<div class="todo"><b>待拍</b></div>'
    vsrc = build.find_src(build.v_img(s['img'])) if s['kind'] == 'chart' else None
    return '<div class="frame">%s%s%s</div>' % (body, lab, sub) + vframe(s, uri, thumb(vsrc, 720) if vsrc else vuri)


def vframe(s, img_uri, v_uri=None):
    """竖版 9:16 整屏画面：横版画面中间裁一条铺满；图片有竖版图就用竖版图。
    标签离顶 260/1920，字幕 60px 离底 420（单位 cqw，跟着卡片宽度缩放）。"""
    e = html.escape
    uri = v_uri or img_uri
    body = '<img class="vfull" src="%s" alt="">' % uri if uri else '<div class="todo"><b>待拍</b></div>'
    warn = '<span class="warn">还没有竖版图，先按横版中间裁</span>' if (s['kind'] == 'chart' and not v_uri) else ''
    lab = '<span class="chip">%s</span>' % e(' / '.join(s['label'][0])) if s.get('label') else ''
    sub = '<span class="vsub">%s</span>' % e(s.get('sub', '')) if s.get('sub') else ''
    return '<div class="vframe">%s%s%s%s</div>' % (body, lab, sub, warn)


def inline(t):
    t = html.escape(t)
    t = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t)
    t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
    t = re.sub(r'~~(.+?)~~', r'<s>\1</s>', t)
    return re.sub(r'【待[^】]*】', lambda m: '<mark class="todo-t">%s</mark>' % m.group(0), t)


def copy_html(name):
    """文案.md 里「## name」那一节 → HTML（来源等其它小节不上页面）。"""
    text = open(HERE.parent / '文案.md', encoding='utf-8').read()
    body = re.search(r'^## %s\n(.*?)(?=^## |\Z)' % re.escape(name), text, re.S | re.M).group(1)
    out = []
    for ln in body.splitlines():
        if ln.strip():
            txt = ln.strip()
            cls = 'li' if re.match(r'^(- |[A-Z]\. )', txt) else 'p'
            out.append('<div class="%s" style="padding-left:%dem">%s</div>'
                       % (cls, (len(ln) - len(ln.lstrip())) // 2, inline(re.sub(r'^- ', '• ', txt))))
    return ''.join(out)


def script_html(shots, en=False):
    """脚本表：中文 = 分镜画面 / 要讲的点 / 字幕；English = 画面说明 / 英文字幕 / 中文字幕对照。"""
    head = ['镜', '时间', '画面', 'English 字幕', '中文字幕（对照）'] if en else ['镜', '时间', '画面', '要讲的点（用自己的话讲）', '字幕']
    out, cur = ['<table class="script%s"><tr>%s</tr>' % ('' if en else ' zh', ''.join('<th>%s</th>' % h for h in head))], None
    for s, t in shots:
        if s['seg'] != cur:
            cur = s['seg']
            name, pace, idea, _ = SEGS[cur]
            title = html.escape(CHAPTERS[cur]) if en else '%s<small>%s · %s</small>' % tuple(map(html.escape, (name, pace, idea)))
            out.append('<tr class="seg"%s><td colspan="5" style="border-left:6px solid %s">%d · %s</td></tr>'
                       % ('' if en else ' id="seg%d"' % cur, COLORS[cur], cur, title))
        label = s.get('label_en' if en else 'label')
        lab = '<div class="lab">%s<b>%s</b></div>' % ('Label: ' if en else '标签：', inline(' / '.join(label[0]))) if label else ''
        say = '<ul>%s</ul>' % ''.join('<li>%s</li>' % inline(x) for x in s.get('say') or ['（不说话，留原声）'])
        mid, last = (inline(s.get('sub_en', '')) + lab, inline(s.get('sub', ''))) if en else (say, inline(s.get('sub', '')) + lab)
        out.append('<tr><td><b>%s</b></td><td class="t">%s<br>%.1fs</td><td>%s%s</td><td>%s</td><td>%s</td></tr>'
                   % (html.escape(s['id']), mmss(t), s['dur'], '' if en else frame(s), inline(s.get('note', '')), mid, last))
    return ''.join(out) + '</table>'


def covers_html():
    """封面：定稿（图片/封面/）> 挑选中（图片/封面方案/，文件名 A_xxx.png）> 占位（图片/封面占位/），只放最靠前的一种。"""
    for d, tip in (('封面', '定稿，各平台全部尺寸'),
                   ('封面方案', '挑一个：直接说「要 B，字改大」就行'),
                   ('封面占位', '占位图：风格还没定，或者还没换成实拍照片')):
        imgs = sorted((HERE.parent / '图片' / d).glob('*.png'))
        if imgs:
            return '<p class="src">%s</p><div class="covers">%s</div>' % (tip, ''.join(
                '<figure><img src="%s" alt=""><figcaption>%s</figcaption></figure>' % (thumb(f, 1000), html.escape(f.stem.replace('_', ' ')))
                for f in imgs))
    return '<div class="doc"><p>还没开始。脚本和文案定了以后，先问作者想要什么风格、有没有参考图。</p></div>'


def subs_html():
    """字幕效果：字幕试选/ 里的视频（A_名字_竖版.mp4 / _横版.mp4）直接嵌进来循环播放。"""
    files = sorted((HERE / '字幕试选').glob('*.mp4'))
    if not files:
        return '<div class="doc"><p>还没开始。素材剪成粗剪以后，用这一期的画面出几种字幕效果来挑。</p></div>'
    tip = '已选定。点视频放大看。' if len(files) <= 2 else '挑一个：直接说「要 F，字再大点」就行，也可以混搭。点视频放大看。'
    out = ['<p class="src">%s</p>' % tip]
    for tag, cls in (('竖版', 'sv'), ('横版', 'sh')):
        out.append('<div class="subs %s">%s</div>' % (cls, ''.join(
            '<figure><video muted loop playsinline preload="auto" onclick="this.requestFullscreen&&this.requestFullscreen()" '
            'src="data:video/mp4;base64,%s"></video><figcaption>%s</figcaption></figure>'
            % (base64.b64encode(f.read_bytes()).decode(), html.escape(f.stem.replace('_', ' ')))
            for f in files if f.stem.endswith(tag))))
    return ''.join(out)


def plan_html():
    """节目规划.md 里标题带「要拍的」那一节 → HTML。"""
    text = (HERE.parent / '节目规划.md').read_text(encoding='utf-8')
    m = re.search(r'^## ([^\n]*要拍的[^\n]*)\n(.*?)(?=^## |\Z)', text, re.S | re.M)
    if not m:
        return '<div class="doc"><p>节目规划.md 里还没有「要拍的」这一节。</p></div>'
    title = re.sub(r'^[一二三四五六七八九十]+、', '', m.group(1))
    out, rows = ['<p>%s</p>' % inline(title)], []      # ponytail: 只认表格和逐行文字，规划里用到别的 Markdown 再加
    for ln in m.group(2).splitlines() + ['']:
        ln = ln.strip()
        if ln.startswith('|'):
            if not re.fullmatch(r'[|:\- ]+', ln):
                tag = 'td' if rows else 'th'
                rows.append('<tr>%s</tr>' % ''.join('<%s>%s</%s>' % (tag, inline(c.strip()), tag) for c in ln.strip('|').split('|')))
            continue
        if rows:
            out.append('<table>%s</table>' % ''.join(rows))
            rows = []
        if ln:
            out.append('<p>%s</p>' % inline(ln))
    return '<div class="doc plan"><h2>拍摄清单</h2>%s</div>' % ''.join(out)


def write_html(shots, total):
    e = html.escape
    vo = any(s.get('say') for s, _ in shots)      # 这期有没有口播
    title = (HERE.parent / '文案.md').read_text(encoding='utf-8').splitlines()[0].lstrip('# ')
    bar = []
    for seg, (name, pace, _, _) in SEGS.items():
        dur = sum(s['dur'] for s, _t in shots if s['seg'] == seg)
        bar.append('<a href="#seg%d" style="flex:%s;background:%s"><b>%d<span class="t"> %s</span></b><i>%s · %.0fs</i></a>'
                   % (seg, dur, COLORS[seg], seg, e(name), e(pace), dur))
    page = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=1440">
<title>{e(title)}</title>
<style>
:root{{--bg:#F7F7F5;--ink:#111;--mute:#666;--y:#FFD400}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,"PingFang SC","Noto Sans CJK SC","Microsoft YaHei",sans-serif}}
header{{padding:28px 32px 8px;max-width:1440px;margin:auto}}
h1{{margin:0;font-size:28px}}
.sum{{color:var(--mute);margin:6px 0 0}}
nav{{position:sticky;top:0;z-index:5;background:var(--bg);padding:10px 32px;max-width:1440px;margin:auto}}
.bar{{display:flex;gap:3px;border-radius:8px;overflow:hidden}}
.bar a{{color:#fff;text-decoration:none;padding:8px 10px;min-width:0;display:flex;flex-direction:column}}
.bar b,.bar i{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .bar i{{font-style:normal;font-size:12px;opacity:.85}}
main{{max-width:1440px;margin:auto;padding:0 32px 60px}}
h2{{font-size:22px;border-bottom:3px solid;padding-bottom:8px}}
.frame{{position:relative;aspect-ratio:16/9;border-radius:8px;overflow:hidden;background:#2b2b2b}}
.frame img{{width:100%;height:100%;object-fit:cover;display:block}}
.todo{{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
  background:repeating-linear-gradient(45deg,#2b2b2b 0 14px,#303030 14px 28px)}}
.todo b{{color:var(--y);font-size:18px;letter-spacing:6px;opacity:.8}}
.chip{{position:absolute;left:8px;top:8px;background:#fff;color:#111;font-size:12px;font-weight:700;padding:2px 6px;border-radius:4px;
  box-shadow:inset 0 -8px 0 var(--y);max-width:80%}}
.sub{{position:absolute;left:50%;bottom:8px;transform:translateX(-50%);background:rgba(255,255,255,.92);color:#111;font-size:12px;
  padding:2px 8px;border-radius:3px;white-space:nowrap;max-width:94%;overflow:hidden;text-overflow:ellipsis}}
.legend{{color:var(--mute);font-size:13px;margin:4px 0 0}} .legend span{{box-shadow:inset 0 -6px 0 var(--y);color:#111;font-weight:700}}
.tabs{{display:flex;gap:6px;margin-bottom:8px}}
.src{{color:var(--mute);font-size:13px;margin:20px 0 0}}
.doc{{background:#fff;border-radius:12px;padding:10px 36px 36px;margin-top:16px;box-shadow:0 1px 4px rgba(0,0,0,.08)}}
.doc h2{{margin:8px 0 10px;border-color:var(--y)}}
.doc .p,.doc .li{{margin:3px 0;line-height:1.75}} .doc .li{{font-weight:500}}
.doc .p,.doc .li{{max-width:980px}}
.doc code{{background:#f0f0ee;border-radius:3px;padding:0 4px;font-size:13px}}
.todo-t{{background:var(--y);padding:0 3px;border-radius:2px}}
.script{{border-collapse:collapse;width:100%;font-size:14px}}
.script th,.script td{{border:1px solid #ddd;padding:7px 9px;vertical-align:top;text-align:left}} .script th{{background:#f4f4f2}}
.script .seg td{{background:#fafaf7;font-weight:700;font-size:15px}} .script .t{{white-space:nowrap;color:var(--mute)}}
.script ul{{margin:0;padding-left:1.1em}} .script td:nth-child(3){{width:27%}} .script td:nth-child(4){{width:36%}} .zh td:nth-child(3){{width:310px}}
.lab{{margin-top:4px;font-size:12px;color:var(--mute)}} .lab b{{box-shadow:inset 0 -6px 0 var(--y);color:#111}}
body:not(.p-zh) .hv{{display:none}}
.tabs button{{font:inherit;font-size:14px;border:1.5px solid #111;background:#fff;border-radius:6px;padding:4px 12px;cursor:pointer}}
.tabs button.on{{background:#111;color:#fff}}
.vframe{{display:none;position:relative;aspect-ratio:9/16;width:100%;border-radius:10px;overflow:hidden;background:#2b2b2b;
  container-type:inline-size;box-shadow:0 0 0 1px #ddd}}
body.v .frame{{display:none}} body.v .vframe{{display:block}}
.script .frame,.script .vframe{{margin-bottom:8px}} .script .frame{{max-width:280px}} .script .vframe{{max-width:170px}}
.seg{{scroll-margin-top:110px}} .seg small{{margin-left:12px;font-size:13px;font-weight:400;color:var(--mute)}}
.covers{{display:flex;flex-wrap:wrap;gap:20px;align-items:flex-end;margin-top:12px}} .covers figure{{margin:0}}
.covers img{{height:420px;display:block;border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.2)}} .covers figcaption{{margin-top:6px;font-weight:700}}
.subs{{display:grid;gap:16px;margin-top:14px}} .sv{{grid-template-columns:repeat(5,1fr)}} .sh{{grid-template-columns:repeat(3,1fr);margin-top:28px}}
.subs figure{{margin:0}} .subs video{{width:100%;display:block;border-radius:8px;cursor:zoom-in}} .subs figcaption{{margin-top:6px;font-weight:700}}
.plan table{{border-collapse:collapse;width:100%}} .plan th,.plan td{{border:1px solid #ddd;padding:8px 10px;text-align:left;vertical-align:top}} .plan th{{background:#f4f4f2}}
.vfull{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.vframe .chip{{left:3.7%;top:13.5%;font-size:5cqw}}
.warn{{position:absolute;left:0;right:0;top:0;background:#E4572E;color:#fff;font-size:4.5cqw;text-align:center;padding:1cqw}}
.vsub{{position:absolute;left:50%;bottom:21.9%;transform:translateX(-50%);width:max-content;max-width:78%;text-align:center;
  background:rgba(255,255,255,.92);color:#111;font-size:5.6cqw;line-height:1.35;padding:.6cqw 2cqw;border-radius:1cqw}}
</style></head><body class="p-zh">
<header><h1>{e(title)}</h1>
<p class="sum">{len(shots)} 镜 · 总长约 {length(total)} · 横版 / 竖版内容相同 · {'时长是估计值，录完口播按真实时间回填' if vo else '没有口播，原声 + 音乐'}</p>
<p class="legend">画面里：左上角 <span>黄底小卡</span> = 标签；底部白条 = 字幕{'（占位，录完换成口播原话）' if vo else ''}；斜纹框 = 还没拍，写的是要拍什么</p></header>
<nav><div class="tabs"><button class="on" data-p="zh" onclick="go('zh')">中文版</button><button data-p="en" onclick="go('en')">English</button><button data-p="cv" onclick="go('cv')">封面</button><button data-p="sb" onclick="go('sb')">字幕效果</button><button data-p="sh" onclick="go('sh')">拍摄清单</button></div>
<div class="tabs hv"><button class="on" onclick="hv(0,this)">横版 16:9</button><button onclick="hv(1,this)">竖版 9:16</button></div></nav>
<main>
<div class="page" id="p-zh"><p class="src">小红书 / 抖音 / B站 共用这一套；黄底 = 待补</p>
<div class="doc"><h2>文案</h2>{copy_html('中文版')}</div><div class="doc"><h2>脚本</h2><div class="bar">{''.join(bar)}</div><br>{script_html(shots)}</div></div>
<div class="page" id="p-en" hidden><p class="src">YouTube / X 共用这一套；X 用 description 第一段 + 视频</p>
<div class="doc"><h2>Copy</h2>{copy_html('English')}{'<div class="li">• chapters（YouTube，按镜头时间自动算，成片后重跑）：</div>' if chapters(shots) else ''}{''.join('<div class="p" style="padding-left:1em">%s</div>' % e(c) for c in chapters(shots))}</div>
<div class="doc"><h2>Script</h2>{script_html(shots, en=True)}</div></div>
<div class="page" id="p-cv" hidden>{covers_html()}</div>
<div class="page" id="p-sb" hidden>{subs_html()}</div>
<div class="page" id="p-sh" hidden>{plan_html()}</div>
</main>
<script>function go(pg){{
  document.querySelectorAll('.page').forEach(x=>x.hidden=(x.id!=='p-'+pg));
  document.body.classList.toggle('p-zh',pg==='zh');
  document.querySelectorAll('[data-p]').forEach(x=>x.classList.toggle('on',x.dataset.p===pg)); document.querySelectorAll('video').forEach(v=>{{if(pg==='sb'){{v.currentTime=0;v.play()}}else v.pause()}}); window.scrollTo(0,0)}}
function hv(v,b){{document.body.classList.toggle('v',!!v);
  b.parentNode.querySelectorAll('button').forEach(x=>x.classList.toggle('on',x===b))}}</script>
</body></html>'''
    open(HERE / '分镜.html', 'w', encoding='utf-8').write(page)


if __name__ == '__main__':
    # 用 build 排好的时间线：口播 at 回填后，这里的时间和章节跟着变
    shots = [(dict(p['spec'], dur=p['end'] - p['start']), p['start']) for p in build.PARTS]
    t = build.TOTAL_DUR
    write_md(shots, t)
    write_html(shots, t)
    print('分镜.md + 分镜.html：%d 镜，%.0f s' % (len(shots), t))
