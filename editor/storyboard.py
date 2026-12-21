"""生成本期的视频制作工作台 分镜.html 和给机检用的 分镜.md。由每期 storyboard.py 加载（传入 build 和 HERE）。
来源：shots.py 的 SEGS 和 SHOTS、文案.md、图片/封面*/、试选/方案.json、节目规划.md 里标题带「要拍的」那一节。标题取 文案.md 第一行。"""
import base64
import html
import io
import re

from PIL import Image

from workspace import write_page

SEGS = build.CFG['SEGS']
CHAPTERS = {k: v[3] for k, v in SEGS.items()}       # 英文段名 / YouTube 章节名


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
    L = ['# 脚本（由 shots.py 镜头表导出：改脚本就改 SHOTS，再跑 python3 storyboard.py）', '',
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
    """缩略画面：视觉图用真图；实拍有素材就抽一帧，没有就画一个示意框（标签/字幕位置和成片一致）。"""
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
    """竖版 9:16 整屏画面：横版画面中间裁一条铺满；视觉图有竖版图就用竖版图。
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
    has_speech = any(s.get('say') for s, _ in shots)
    head = ['镜号','时间','画面','English 字幕','中文字幕'] if en else ['镜号','时间','画面','画面说明','字幕']
    if has_speech and not en:
        head[3] = '画面与口播要点'
    out, cur = ['<table class="script%s"><tr>%s</tr>' % ('' if en else ' zh', ''.join('<th>%s</th>' % h for h in head))], None
    for s, t in shots:
        if s['seg'] != cur:
            cur = s['seg']
            name, pace, idea, _ = SEGS[cur]
            title = html.escape(CHAPTERS[cur]) if en else '%s<small>%s · %s</small>' % tuple(map(html.escape, (name, pace, idea)))
            anchor = ('en-seg' if en else 'seg') + str(cur)
            out.append(f'<tr class="seg" id="{anchor}"><td colspan="5"><span>{cur:02d}</span>{title}</td></tr>')
        label = s.get('label_en' if en else 'label')
        lab = '<div class="lab">%s</div>' % inline(' / '.join(label[0])) if label else ''
        note = inline(s.get('note',''))
        speech = ''.join('<li>'+inline(x)+'</li>' for x in s.get('say') or [])
        say = '<ul>'+speech+'</ul>' if speech else ('<small>无口播</small>' if has_speech else '')
        mid, last = (inline(s.get('sub_en',''))+lab, inline(s.get('sub',''))) if en else (note+say, inline(s.get('sub',''))+lab)
        picture = note if en else frame(s)
        source = html.escape('|'.join(s[k] for k in ('src','left','right') if s.get(k)))
        sid = html.escape(s['id'])
        out.append(f'<tr data-shot="{sid}" data-source="{source}"><td><b>{sid}</b></td>'
                   f'<td class="t">{mmss(t)}<small>{s["dur"]:.1f} s</small></td><td>{picture}</td>'
                   f'<td data-head="{head[3]}">{mid or "—"}</td><td data-head="{head[4]}">{last or "—"}</td></tr>')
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
    return '<div class="doc plan">%s</div>' % ''.join(out)


def write_html(shots, total):
    e = html.escape
    vo = any(s.get('say') for s, _ in shots)      # 这期有没有口播
    title = (HERE.parent / '文案.md').read_text(encoding='utf-8').splitlines()[0].lstrip('# ')
    def chapters_bar(en=False):
        items = []
        for seg, (name, pace, _, _) in SEGS.items():
            duration = sum(s['dur'] for s, _ in shots if s['seg']==seg)
            if not duration:
                continue
            key = ('en-seg' if en else 'seg') + str(seg)
            text = e(CHAPTERS[seg] if en else name)
            items.append(f'<a href="#{key}" data-segment="{seg}"><span class="still"><i>{seg:02d}</i></span>'
                         f'<span class="segment-name"><b>{text}</b><small>{duration:.1f}s</small></span></a>')
        return '<div class="chapters">'+''.join(items)+'</div>'

    # 素材到位后优先显示镜头，筹备期先展开文案。
    expand = '' if any(not p['missing'] for p in build.PARTS) else ' open'
    from layout import layout
    content=f'''
<div class="page" id="p-zh" hidden>
<details class="doc copy"{expand}><summary><strong data-icon="copy">发布文案</strong><span>小红书 · 抖音 · B站</span></summary><div class="copy-body">{copy_html('中文版')}</div></details>
<div class="doc board"><div class="heading"><h2>分镜脚本</h2><small>{len(SEGS)} 个段落</small>
<div class="group hv"><button class="on" data-icon="wide" onclick="hv(0,this)">横版 16:9</button><button data-icon="tall" onclick="hv(1,this)">竖版 9:16</button></div></div>
{chapters_bar()}
{script_html(shots)}</div></div>
<div class="page" id="p-en" hidden>
<details class="doc copy"{expand}><summary><strong data-icon="copy">Publication copy</strong><span>YouTube · X</span></summary><div class="copy-body">{copy_html('English')}{'<div class="li">YouTube chapters</div>' if chapters(shots) else ''}{''.join('<div class="p">%s</div>' % e(c) for c in chapters(shots))}<p class="src">X 用简介第一段和视频，短于一分钟的视频省略章节。</p></div></details>
<div class="doc board"><div class="heading"><h2>Storyboard</h2><small>{len(SEGS)} sections</small></div>{chapters_bar(True)}{script_html(shots, en=True)}</div></div>
<div class="page" id="p-cv" hidden><div class="heading"><h2>封面</h2></div>{covers_html()}</div>
<div class="page" id="p-sb" hidden></div>
<div class="page" id="p-sh" hidden><div class="heading"><h2>拍摄清单</h2></div>{plan_html()}</div>
'''
    page=layout(HERE,title,content,len(shots),mmss(total),vo)
    write_page(HERE,page)


if __name__ == '__main__':
    # 用 build 排好的时间线：口播 at 回填后，这里的时间和章节跟着变
    shots = [(dict(p['spec'], dur=p['end'] - p['start']), p['start']) for p in build.PARTS]
    t = build.TOTAL_DUR
    write_md(shots, t)
    write_html(shots, t)
    print('分镜.md + 分镜.html：%d 镜，%.0f s' % (len(shots), t))
