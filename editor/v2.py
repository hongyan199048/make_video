"""make-video 公共剪辑引擎。由每期 build.py 加载，配置在 shots.py。"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

# 中间文件和渲染结果，可以随时删；MAKE_VIDEO_CACHE 换位置
ROOT = (Path(os.environ.get('MAKE_VIDEO_CACHE') or Path.home() / '.cache' / 'make-video').expanduser() /
        (PROJECT.name + '-' + hashlib.md5(str(PROJECT).encode()).hexdigest()[:8]) / CONFIG.stem).resolve()
SRC = PROJECT
WORK = ROOT / 'work'
OUT = ROOT / ('preview' if os.getenv('PREVIEW') == '1' else 'out')
EN = os.environ.get('EN') == '1'
PREVIEW = os.environ.get('PREVIEW') == '1'
SUFFIX = '_EN' if EN else ''
CLIPS = WORK / 'clips'
TXT = WORK / 'txt'
SHEET = WORK / 'sheet'
PNG = WORK / 'png'
CLEAN = WORK / 'clean'
FF = os.environ.get('FFMPEG', 'ffmpeg')
PROBE = os.environ.get('FFPROBE', 'ffprobe')

FPS = 30
W, H = 1920, 1080
VW, VH = 1080, 1920
LIGHT = '0xF7F7F5'
INK = '0x111111'
YELLOW = '0xFFD400'
FONTDIR = ROOT / 'fonts'              # 字体拷到缓存里用：ffmpeg 滤镜不认带冒号、引号的路径
FONT_BLACK = str(FONTDIR / 'NotoSansSC-Black.otf')
FONT_BOLD = str(FONTDIR / 'NotoSansSC-Bold.otf')


def copy_fonts():
    src = PROJECT.parent.parent / '字体'          # 工作目录/字体，各期共用
    if not src.is_dir():
        sys.exit('找不到 %s。本期目录要放在 工作目录/项目/ 下面' % src)
    FONTDIR.mkdir(parents=True, exist_ok=True)
    for p in src.glob('*.[ot]tf'):
        d = FONTDIR / p.name
        if not d.exists() or d.stat().st_size != p.stat().st_size:
            shutil.copy2(p, d)


copy_fonts()
# 仅图像、转场逻辑变化时才更新切片版本。全工程签名始终包含完整引擎。
CLIP_REV = '4ed26c7b302f'
VER = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]

# 音频
VOICE = '素材/口播/口播_合成.wav'
BGM = '素材/音乐/bgm.mp3'          # 来源和许可写进同目录的 LICENSE.md
BGM_GAIN_DB = CFG.get('BGM_GAIN_DB', -6)
VOICE_GAIN_DB = CFG.get('VOICE_GAIN_DB', -3)
BGM_DUCK = 'threshold=0.08:ratio=4:attack=5:release=300:makeup=1:level_sc=1'
BGM_FADE_IN, BGM_FADE_OUT = 1.5, 2.0
LOUD_I, LOUD_TP = -16, -1.9
SUB_EN = '素材/口播/字幕_英文.srt'
SUB_H = SUB_EN if EN else '素材/口播/字幕_横版.srt'
SUB_V = SUB_EN if EN else '素材/口播/字幕_竖版.srt'
SUB_2 = '素材/口播/字幕_横版.srt' if EN else SUB_EN      # 双语里排在下面的那种

if PREVIEW:
    X264 = ['-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '28', '-pix_fmt', 'yuv420p',
            '-video_track_timescale', '90000']
else:
    X264 = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', '-pix_fmt', 'yuv420p',
            '-video_track_timescale', '90000']

# 竖版：整屏都是画面（横版中间裁 9:16），不放顶部标题条；标签 + 下方大字幕叠在画面上
V_LBL_Y = 260          # 竖版标签离顶（避开平台顶部状态栏/搜索栏）

SHOTS = CFG['SHOTS']
SEG_NAME = {k: v[0] for k, v in CFG['SEGS'].items()}
DELOGO = CFG.get('DELOGO', {})
V = CFG['V']
TITLE = CFG.get('TITLE') or PROJECT.name
if Path(TITLE).name != TITLE:
    raise ValueError('片名不能含路径')
# ---------------------------------------------------------------------------

def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


def run(cmd, quiet=True):
    t0 = time.time()
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        sys.stderr.write('CMD FAILED: ' + ' '.join(cmd) + '\n')
        sys.stderr.write(p.stdout[-3000:] + '\n' + p.stderr[-5000:] + '\n')
        raise SystemExit(1)
    if not quiet:
        log('ok %.1fs: %s' % (time.time() - t0, ' '.join(cmd[:6])))
    return p.stderr


def fr(dur):
    return int(round(dur * FPS))


def txtfile(tag, text):
    TXT.mkdir(parents=True, exist_ok=True)
    p = TXT / (tag + '.txt')
    p.write_text(text, encoding='utf-8')
    return str(p)


def even(n):
    n = int(round(n))
    return n - (n % 2)


def find_src(rel):
    """素材路径 → 实际文件；同名不同扩展名（.MOV/.mov/.mp4）也算。没有返回 None。"""
    if not rel:
        return None
    p = SRC / rel
    if p.exists():
        return p
    hits = sorted(p.parent.glob(p.stem + '.*')) if p.parent.exists() else []
    return hits[0] if hits else None


def en_img(rel):
    return str(Path(rel).with_name(Path(rel).stem + '_en' + Path(rel).suffix)) if EN else rel


# ---------------- PIL 量字 ----------------

_font_cache = {}


def pil_font(path, size):
    key = (path, size)
    if key not in _font_cache:
        from PIL import ImageFont
        idx = 0
        for i in range(6):
            try:
                f = ImageFont.truetype(path, size, index=i)
            except Exception:
                break
            if 'SC' in f.getname()[0]:
                idx = i
                break
        _font_cache[key] = ImageFont.truetype(path, size, index=idx)
    return _font_cache[key]


def text_w(path, size, s):
    return int(round(pil_font(path, size).getlength(s)))


# ---------------- 圆角 PNG ----------------

def png_rounded(path, w, h, r, rgb=(255, 255, 255), alpha=255, inset=0, blur=0):
    path = Path(path)
    if path.exists():
        return path
    from PIL import Image, ImageDraw, ImageFilter
    S = 4
    im = Image.new('RGBA', (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([inset * S, inset * S, w * S - 1 - inset * S, h * S - 1 - inset * S],
                        radius=r * S, fill=(rgb[0], rgb[1], rgb[2], alpha))
    im = im.resize((w, h), Image.LANCZOS)
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    im.save(path)
    return path


def png_media_mask(tw, th):
    return png_rounded(PNG / ('mask_media_%dx%d.png' % (tw, th)), tw, th, 18, (255, 255, 255), 255)


def png_media_shadow(tw, th):
    return png_rounded(PNG / ('sh_media_%dx%d.png' % (tw + 40, th + 40)),
                       tw + 40, th + 40, 18, (0, 0, 0), 46, inset=20, blur=10)


def hl_filters(line, hl, x_line, y_line, fs, font, tag):
    f = []
    if hl and hl in line:
        i0 = line.find(hl)
        pre = text_w(font, fs, line[:i0])
        kw = text_w(font, fs, line[i0:i0 + len(hl)])
        f.append('drawbox=x=%d:y=%.1f:w=%d:h=%.1f:color=%s:t=fill'
                 % (x_line + pre - 3, y_line + fs * 0.50, int(kw) + 6, fs * 0.45, YELLOW))
    f.append('drawtext=fontfile=%s:textfile=%s:fontcolor=%s:fontsize=%d:x=%d:y=%d'
             % (font, txtfile(tag, line), INK, fs, x_line, y_line))
    return f


# ---------------- 左上角白色圆角标签 ----------------

LBL_X, LBL_Y = 120, 100
LBL_FS, LBL_LH = 56, 74
LBL_PADX, LBL_PADY = 32, 24


def label_size(label):
    lines, hl = label
    widths = [text_w(FONT_BOLD, LBL_FS, ln) for ln in lines]
    return widths, max(widths) + 2 * LBL_PADX, (len(lines) - 1) * LBL_LH + LBL_FS + 2 * LBL_PADY


def label_pngs(label):
    _, lw, lh = label_size(label)
    tag = '%dx%d' % (lw, lh)
    png = png_rounded(PNG / ('label_%s.png' % tag), lw, lh, 12, (255, 255, 255), 255)
    sh = png_rounded(PNG / ('lsh_%s.png' % tag), lw + 30, lh + 30, 12, (0, 0, 0), 40, inset=15, blur=8)
    return sh, png


def label_filters(label, x0=LBL_X, y0=LBL_Y):
    lines, hl = label
    f = []
    for i, ln in enumerate(lines):
        f += hl_filters(ln, hl, x0 + LBL_PADX, y0 + LBL_PADY + i * LBL_LH, LBL_FS, FONT_BOLD,
                        'lbl_%d_%d' % (i, abs(hash(ln)) % 100000))
    return f


def finish(inputs, fc, tail, N, out, label=None, lx=LBL_X, ly=LBL_Y, post=()):
    """inputs/fc 已经把画面做到 tail 这个 pad；这里叠左上角标签（白卡 + 阴影 + 荧光笔底）和 post 滤镜。"""
    filt = list(post)
    if label:
        n_in = inputs.count('-i')
        sh, lp = label_pngs(label)
        inputs = inputs + ['-loop', '1', '-i', str(sh), '-loop', '1', '-i', str(lp)]
        fc += '%s[%d:v]overlay=%d:%d[l0];[l0][%d:v]overlay=%d:%d[l1];' % (
            tail, n_in, lx - 15, ly - 11, n_in + 1, lx, ly)
        tail = '[l1]'
        filt += label_filters(label, lx, ly)
    fc += tail + ','.join(filt + ['format=yuv420p']) + '[v]'
    return ([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error'] + inputs +
            ['-filter_complex', fc, '-map', '[v]', '-frames:v', str(N), '-r', str(FPS), '-an']
            + X264 + [str(out)])


def bg(w, h):
    return ['-f', 'lavfi', '-i', 'color=c=%s:s=%dx%d:r=%d' % (LIGHT, w, h, FPS)]


def vid_in(path, t0, t1, N):
    """视频入出点：只给 t0 → 1× 取 N 帧；给 t1 → [t0,t1] 变速填满 N 帧。先抽帧再缩放（4K 快放省算力）。"""
    t0 = t0 or 0.0
    tlen = (t1 - t0) if t1 is not None else N / FPS
    k = N / (tlen * FPS)
    return (['-ss', '%.3f' % t0, '-t', '%.3f' % tlen, '-i', str(path)],
            ['setpts=(PTS-STARTPTS)*%.5f' % k, 'fps=%d' % FPS])


def fill(w, h):
    return 'scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1' % (w, h, w, h)


def grade(s):
    """逐镜校色：grade=(红, 绿, 蓝 增益, gamma)。增益按黑色外壳表面校到中性灰，再按亮度归一。"""
    if not s.get('grade'):
        return []
    rr, gg, bb, gm = s['grade']
    return ['colorchannelmixer=rr=%.3f:gg=%.3f:bb=%.3f' % (rr, gg, bb)] + (['eq=gamma=%.2f' % gm] if gm != 1 else [])


def fit(w, h):
    return ('scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=%s,setsar=1'
            % (w, h, w, h, LIGHT))


TPAD = 'tpad=stop_mode=clone:stop_duration=30'   # 素材比镜长短时补最后一帧，不出黑


def kb_chain(kb, N, w=W, h=H):
    """图片推近 kb%（smoothstep 缓入缓出），zoompan 从单帧生成 N 帧。"""
    u = '(on/{d})'.format(d=max(N - 1, 1))
    z = '1+{a:.4f}*({u}*{u}*(3-2*{u}))'.format(a=kb / 100.0, u=u)
    return ("zoompan=z='%s':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=%d:s=%dx%d:fps=%d"
            % (z, N, w, h, FPS))


# ---------------- 横版各类镜头 ----------------

def cmd_img(path, kb, label, N, out):
    fc = '[0:v]%s,%s[c0];' % (fit(W, H), kb_chain(kb, N))
    return finish(['-i', str(path)], fc, '[c0]', N, out, label)


def cmd_real(p, N, out):
    s = p['spec']
    inp, ch = vid_in(find_src(s['src']), s.get('t0'), s.get('t1'), N)
    fc = '[0:v]%s[c0];' % ','.join(ch + ([s['crop_h']] if s.get('crop_h') else []) + [fill(W, H)] + grade(s) + [TPAD])
    return finish(inp, fc, '[c0]', N, out, s.get('label'))


SPLIT_W, SPLIT_H, SPLIT_Y = 900, 506, 287
SPLIT_LX, SPLIT_RX = 40, 980


def cmd_split(p, N, out):
    """左实拍（裁满 16:9 卡片）右录屏（整窗口缩进卡片，不裁界面；有 delogo 走 clean 版）。"""
    s = p['spec']
    li, lch = vid_in(find_src(s['left']), s.get('left_t0'), s.get('left_t1'), N)
    ri, rch = vid_in(clean_of(s['right']), s.get('right_t0'), s.get('right_t1'), N)
    mk, sh = png_media_mask(SPLIT_W, SPLIT_H), png_media_shadow(SPLIT_W, SPLIT_H)
    inputs = li + ri + ['-loop', '1', '-i', str(mk), '-loop', '1', '-i', str(sh)] + bg(W, H)
    fc = ('[0:v]%s[a];[1:v]%s[b];[2:v]format=gray,split[m1][m2];[3:v]split[h1][h2];'
          '[a][m1]alphamerge[ca];[b][m2]alphamerge[cb];'
          '[4:v][h1]overlay=%d:%d[s1];[s1][h2]overlay=%d:%d[s2];[s2][ca]overlay=%d:%d[s3];'
          '[s3][cb]overlay=%d:%d[c0];'
          % (','.join(lch + [fill(SPLIT_W, SPLIT_H), TPAD]), ','.join(rch + [fit(SPLIT_W, SPLIT_H), TPAD]),
             SPLIT_LX - 20, SPLIT_Y - 12, SPLIT_RX - 20, SPLIT_Y - 12,
             SPLIT_LX, SPLIT_Y, SPLIT_RX, SPLIT_Y))
    return finish(inputs, fc, '[c0]', N, out, s.get('label'))


# ---------------- 占位卡 ----------------

def placeholder_png(p):
    """浅底色卡：镜号（黄底）+ 段 + 画面说明 + 缺哪个文件。"""
    path = PNG / ('ph_%s.png' % p['key'])
    if path.exists():
        return path
    from PIL import Image, ImageDraw
    im = Image.new('RGB', (W, H), (0xF7, 0xF7, 0xF5))
    d = ImageDraw.Draw(im)

    def center(y, s, font, fill, hl=False):
        w = font.getlength(s)
        x = (W - w) / 2
        if hl:
            d.rectangle([x - 6, y + font.size * 0.62, x + w + 6, y + font.size * 1.12], fill=(0xFF, 0xD4, 0x00))
        d.text((x, y), s, font=font, fill=fill)

    s = p['spec']
    center(250, p['id'], pil_font(FONT_BLACK, 150), (0x11, 0x11, 0x11), hl=True)
    center(470, '段 %d · %s · %.1f s · %s' % (p['seg'], SEG_NAME.get(p['seg'], ''), p['frames'] / FPS,
                                            {'real': '实拍', 'chart': '图片', 'split': '分屏'}[p['kind']]),
           pil_font(FONT_BOLD, 40), (0x55, 0x55, 0x55))
    for i, ln in enumerate(textwrap.wrap(s.get('note', ''), 36)[:3]):
        center(560 + 66 * i, ln, pil_font(FONT_BOLD, 46), (0x11, 0x11, 0x11))
    center(830, '占位：缺 ' + ' ｜ '.join(p['missing']), pil_font(FONT_BOLD, 28), (0x88, 0x88, 0x88))
    d.text((W - 200, 40), '占位粗剪', font=pil_font(FONT_BOLD, 30), fill=(0x99, 0x99, 0x99))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def chart_safe(src):
    """横版视觉图缩到 86% 贴顶居中，底下留出字幕区（图底色同为 #F7F7F5，看不出缩放）。"""
    from PIL import Image
    out = PNG / ('safe_%s' % Path(src).name)
    if not out.exists() or out.stat().st_mtime < Path(src).stat().st_mtime:
        im = Image.open(src).convert('RGB').resize((1652, 929), Image.LANCZOS)
        bgim = Image.new('RGB', (1920, 1080), (0xF7, 0xF7, 0xF5))
        bgim.paste(im, ((1920 - 1652) // 2, 10))
        bgim.save(out)
    return out


def render_h(p, out):
    s = p['spec']
    if p['missing']:
        return cmd_img(placeholder_png(p), 0, s.get('label'), p['frames'], out)
    if p['kind'] == 'chart':
        return cmd_img(chart_safe(find_src(s['img'])), s.get('kb', 4), s.get('label'), p['frames'], out)
    if p['kind'] == 'split':
        return cmd_split(p, p['frames'], out)
    return cmd_real(p, p['frames'], out)


# ---------------- 竖版 ----------------

def render_v(p, hclip, out):
    """竖版：整屏都是画面，不垫底色、不放顶部标题条。
    实拍 = 源素材中间裁 9:16 铺满；视觉图用竖版图 *_9x16.png 铺满（没有就从横版图中间裁，会缺两边）；
    占位卡 = 横版切片中间裁。标签叠在 y=V_LBL_Y，字幕最后统一烧（离底 420）。"""
    s, N = p['spec'], p['frames']
    if not p['missing'] and p['kind'] == 'real':
        inp, ch = vid_in(find_src(s['src']), s.get('t0'), s.get('t1'), N)
        fc = '[0:v]%s[c0];' % ','.join(ch + ([s['crop_v']] if s.get('crop_v') else []) + [fill(VW, VH)] + grade(s) + [TPAD])
        return finish(inp, fc, '[c0]', N, out, s.get('label'), 40, V_LBL_Y)
    if not p['missing'] and p['kind'] == 'chart':
        src = find_src(v_img(s['img'])) or find_src(s['img'])
        fc = '[0:v]%s[c0];' % fill(VW, VH)
        return finish(['-loop', '1', '-i', str(src)], fc, '[c0]', N, out, s.get('label'), 40, V_LBL_Y)
    fc = '[0:v]fps=%d,%s[c0];' % (FPS, fill(VW, VH))
    return finish(['-i', str(hclip)], fc, '[c0]', N, out)


def v_img(rel):
    """竖版视觉图：图a_xxx.png → 图a_xxx_9x16.png（英文版 _en_9x16.png）。"""
    r = Path(en_img(rel))
    return str(r.with_name(r.stem + '_9x16' + r.suffix))


# ---------------- 字幕 ASS ----------------

def ts_ass(sec):
    return '%d:%02d:%05.2f' % (int(sec // 3600), int(sec % 3600 // 60), sec % 60)


def srt_parse(path, join):
    raw = Path(path).read_text(encoding='utf-8').replace('\r', '')
    cues = []
    for b in re.split(r'\n\s*\n', raw.strip()):
        lines = [x for x in b.split('\n') if x.strip()]
        if len(lines) < 2:
            continue
        m = re.match(r'(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)', lines[1])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        st = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        en = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        cues.append((st, en, join.join(x.strip() for x in lines[2:])))
    return cues


def placeholder_cues(parts):
    """没有字幕文件（没有口播的片子就一直没有）：每镜的 sub / sub_en 当一条字幕（镜头首尾各留 0.15 s），断行由样式自己定。"""
    k, k2 = ('sub_en', 'sub') if EN else ('sub', 'sub_en')
    return [(p['start'] + 0.15, p['end'] - 0.15, p['spec'][k], p['spec'].get(k2, '')) for p in parts if p['spec'].get(k)]


def pair_cues(cues, other):
    """给每条主字幕配上另一种语言里时间重叠最多的那条。"""
    out = []
    for st, en, t in cues:
        o = max(other, key=lambda c: min(en, c[1]) - max(st, c[0]), default=None)
        out.append((st, en, t, o[2] if o and min(en, o[1]) > max(st, o[0]) else ''))
    return out


# 字幕样式：作者每期从试选里挑一种，填进 SUB_STYLE（看工作台的「创意试选」标签）。
SUB_STYLE = CFG['SUB_STYLE']
SUB_KEYS = CFG.get('SUB_KEYS', [])
SUB_FONT = {'black': (FONT_BLACK, 'Noto Sans SC Black'), 'smiley': (str(FONTDIR / 'SmileySans-Oblique.ttf'), 'Smiley Sans Oblique'),
            'kai': (str(FONTDIR / 'LXGWWenKai-Medium.ttf'), 'LXGW WenKai Medium')}
SHADE = r'\bord5\blur9\3c&H000000&\3a&H30&'     # 字后面一圈柔和的暗影，不是硬描边
Y_ASS, INK_ASS = '&H00D4FF&', '&H111111&'


def sub_font(f, px):
    """ASS 的 \\fs 是行高，换算成字高 px。"""
    asc, desc = pil_font(SUB_FONT[f][0], 1000).getmetrics()
    return r'\fn%s\fs%.1f' % (SUB_FONT[f][1], px * (asc + desc) / 1000)


def sub_w(f, px, s):
    return text_w(SUB_FONT[f][0], px, s)


def sub_lines(f, px, text, maxw):
    """逗号处断行；单行放不下先缩字，要缩到 85% 以下才再断一行（中文只断在英文词前面，英文断在中间的空格）。返回 (字号, 行)。"""
    out = []
    for ln in re.split(r'，|, |\\N', text):
        cuts = [i for i, c in enumerate(ln) if c == ' ' and i and (ln.isascii() or (ln[i + 1].isascii() and not ln[i - 1].isascii()))]
        if cuts and sub_w(f, px, ln) * 0.85 > maxw:
            i = min(cuts, key=lambda i: max(sub_w(f, px, ln[:i]), sub_w(f, px, ln[i + 1:])))
            out += [ln[:i], ln[i + 1:]]
        else:
            out.append(ln)
    return min(px, int(px * maxw / max(sub_w(f, px, ln) for ln in out))), out


def sub_key(text):
    return next((k for k in SUB_KEYS if k in text), '')


def box(x, y, w, h, slant=0):
    return r'\an7\pos(%d,%d)\bord0\shad0\1c%s\p1' % (x, y, Y_ASS), 'm %d 0 l %d 0 %d %d 0 %d' % (slant, w + slant, w, h, h)


def sub_cover(text, en, g):      # F 封面同款：左对齐超粗白字，关键词黄，逐行往上滑入
    px, lines = sub_lines('black', g['px'], text, g['maxw'])
    k, out = sub_key(text), []
    for i, ln in enumerate(lines):
        y = g['y'] - px * 0.5 - (len(lines) - 1 - i) * px * 1.2
        body = ln.replace(k, r'{\1c%s}%s{\1c&HFFFFFF&}' % (Y_ASS, k), 1) if k else ln
        out.append((i * 0.12, r'{\an4\move(%d,%d,%d,%d,0,180)\fad(140,80)%s%s}%s' % (g['x'], y + 36, g['x'], y, sub_font('black', px), SHADE, body)))
    return out


def sub_giant(text, en, g):      # G 关键词超大弹出，整句小字放下面
    k = sub_key(text)
    big = min(int(g['px'] * 2), int(g['px'] * 2 * g['maxw'] / max(1, sub_w('black', int(g['px'] * 2), k or text))))
    small = int(g['px'] * 0.68)
    small = min(small, int(small * g['maxw'] / sub_w('black', small, text.replace('，', ' '))))      # 整句一行，放不下就缩
    y = g['y'] - small * 0.5
    return [(0.12, r'{\an4\pos(%d,%d)%s%s\1c%s\fscx55\fscy55\fad(60,80)\t(0,130,\fscx108\fscy108)\t(130,210,\fscx100\fscy100)}%s'
             % (g['x'], y - small * 0.75 - big * 0.55, sub_font('black', big), SHADE, Y_ASS, k or text)),
            (0.0, r'{\an4\pos(%d,%d)%s%s\fad(120,80)}%s' % (g['x'], y, sub_font('black', small), SHADE, text.replace('，', ' ')))]


def sub_tape(text, en, g):       # H 黄色斜条 + 得意黑黑字，从左往右扫出来
    px, lines = sub_lines('smiley', int(g['px'] * 1.15), text, g['maxw'] - 60)
    out, h, pad = [], int(px * 1.32), int(px * 0.3)
    for i, ln in enumerate(lines):
        w, top = int(sub_w('smiley', px, ln) * (1.04 if ln.replace('\u00a0', ' ').isascii() else 1)) + 2 * pad, g['y'] - h - (len(lines) - 1 - i) * (h + 8)
        x = g['x'] + i * 28
        clip = r'\clip(%d,%d,%d,%d)\t(0,220,\clip(%d,%d,%d,%d))' % (x, top, x, top + h, x, top, x + w + 40, top + h)
        tag, path = box(x, top, w, h, int(h * 0.16))
        out += [(i * 0.14, '{%s%s\\fad(0,80)}%s' % (tag, clip, path)),
                (i * 0.14, r'{\an4\pos(%d,%d)%s\bord0\shad0\1c%s%s\fad(0,80)}%s'
                 % (x + pad + h * 0.08, top + h / 2, sub_font('smiley', px), INK_ASS, clip, ln))]
    return out


def sub_doc(text, en, g):        # I 楷体居中 + 英文小字，慢慢淡入
    px, lines = sub_lines('kai', g['px'], text, g['maxw'])
    e = int(g['px'] * 0.5)
    e = int(e * min(1, max(0.75, g['maxw'] / sub_w('kai', e, en or text))))       # 英文尽量缩成一行
    el = [] if not en or en == text else [en] if sub_w('kai', e, en) <= g['maxw'] * 1.02 else textwrap.wrap(en, int(len(en) * 0.6))
    n, out = len(el), []
    for i, ln in enumerate(lines):
        y = g['y'] - n * e * 1.3 - px * 0.6 - (len(lines) - 1 - i) * px * 1.25
        out.append((0, r'{\an5\pos(%d,%d)%s\fsp4%s\fad(350,200)}%s' % (g['cx'], y, sub_font('kai', px), SHADE, ln)))
    for i, ln in enumerate(el):
        out.append((0.1, r'{\an5\pos(%d,%d)%s%s\fad(350,200)}%s' % (g['cx'], g['y'] - (n - 1 - i) * e * 1.3 - e * 0.6, sub_font('kai', e), SHADE, ln)))
    return out


def sub_marker(text, en, g):     # J 白字，荧光笔划过关键词，划到的字变黑
    px, lines = sub_lines('black', int(g['px'] * 0.9), text, g['maxw'])
    k, out = sub_key(text), []
    for i, ln in enumerate(lines):
        y = g['y'] - px * 0.6 - (len(lines) - 1 - i) * px * 1.36
        body = ln
        if k and k in ln:
            x, w, h = g['x'] + sub_w('black', px, ln[:ln.index(k)]) - px * 0.1, sub_w('black', px, k) + px * 0.2, px * 1.16
            tag, path = box(x, y - h / 2, w, h, int(px * 0.08))
            out.append((0.35, r'{%s\clip(%d,%d,%d,%d)\t(0,260,\clip(%d,%d,%d,%d))\fad(0,80)}%s'
                        % (tag, x, y - h, x, y + h, x, y - h, x + w + px, y + h, path)))
            body = ln.replace(k, r'{\t(380,540,\1c%s\3a&HFF&)}%s{\r\1c&HFFFFFF&%s%s}' % (INK_ASS, k, sub_font('black', px), SHADE), 1)
        out.append((0, r'{\an4\pos(%d,%d)%s%s\fad(120,80)}%s' % (g['x'], y, sub_font('black', px), SHADE, body)))
    return out


SUB_STYLES = {'F': ('封面同款大字', sub_cover), 'G': ('关键词超大', sub_giant), 'H': ('黄色斜条', sub_tape),
              'I': ('楷体中英双语', sub_doc), 'J': ('荧光笔划重点', sub_marker)}


def sub_bi(style, text, text2, g):
    """双语：text 大、在上，text2 小、在下（能一行就一行）。整块高度和单语两行差不多，免得挡住手上的动作。"""
    if style == 'I' or not text2:         # I 自己就是上下两种语言
        return SUB_STYLES[style][1](text, text2, g)
    f = 'smiley' if style == 'H' else 'black'
    g2, k = dict(g, px=g['px'] * 0.62), 1.15 if style == 'H' else 1
    one, maxw = text2.replace(', ', ',\u00a0').replace('，', '\u00a0\u00a0'), g['maxw'] - (60 if style == 'H' else 0)
    if sub_w(f, int(g2['px'] * k), one) * 0.85 <= maxw:      # 换成不换行空格，逗号处就不断行
        text2 = one
    px, lines = sub_lines(f, int(g2['px'] * k), text2, maxw)
    up = len(lines) * (int(px * 1.32) + 8) + 4
    return SUB_STYLES[style][1](text, '', dict(g, y=g['y'] - up)) + (sub_tape if style == 'H' else sub_cover)(text2, '', g2)


def marker_events(parts, vertical):
    """每个标注为 (镜内开始, 结束, 起点x, y, 终点x, y, 半径)，坐标为裁切后的像素。"""
    for p in parts:
        for start, end, x, y, x2, y2, r in p['spec'].get('rings_v' if vertical else 'rings_h', ()):
            if not (0 <= start < end <= p['frames']/FPS and r >= 4):
                raise ValueError(f"{p['id']} 标注时间或半径有误")
            k = round(.552285*r)
            shape = (f'm {r} 0 b {r} {k} {k} {r} 0 {r} {-k} {r} {-r} {k} {-r} 0 '
                     f'{-r} {-k} {-k} {-r} 0 {-r} {k} {-r} {r} {-k} {r} 0')
            t0,t1 = ts_ass(p['start']+start), ts_ass(p['start']+end)
            yield (f'Dialogue: 0,{t0},{t1},Default,,0,0,0,,'
                   rf'{{\an7\move({x},{y},{x2},{y2})\fad(70,90)\p1\bord4\shad0\3c&H00D4FF&\1a&HFF&}}' + shape)


def write_ass(cues, out_path, play_w, play_h, style=None):
    """烧进画面的字幕。横竖版同一种样式：竖版字大一些，底边抬高，避开平台的标题和按钮。"""
    g = (dict(px=80, x=64, y=1550, cx=540, maxw=880) if play_h > play_w else dict(px=67, x=120, y=1030, cx=960, maxw=1400))
    head = [
        '[Script Info]', 'ScriptType: v4.00+', 'PlayResX: %d' % play_w, 'PlayResY: %d' % play_h,
        'WrapStyle: 2', 'ScaledBorderAndShadow: yes', '',
        '[V4+ Styles]',
        'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, '
        'Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, '
        'Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
        'Style: Default,Noto Sans SC Black,87,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,2,0,0,58,1',
        '', '[Events]',
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',
    ]
    cues, ev = [c for c in cues if c[0] < TOTAL_DUR], []
    if style is None:
        ev.extend(marker_events(PARTS, play_h > play_w))
    for st, en, t, t2 in cues:
        shot = next((p['spec'] for p in PARTS if p['start'] <= st < p['end']), {})
        pos = 'sub_y_v' if play_h > play_w else 'sub_y_h'
        geo = dict(g, y=shot.get(pos, g['y']))
        for n, (delay, body) in enumerate(sub_bi(style or SUB_STYLE, t, t2, geo)):
            ev.append('Dialogue: %d,%s,%s,Default,,0,0,0,,%s' % (n, ts_ass(st + delay), ts_ass(min(en, TOTAL_DUR)), body))
    Path(out_path).write_text('\n'.join(head + ev) + '\n', encoding='utf-8')
    return len(cues)


def ass_vf(ass):
    return 'ass=%s:fontsdir=%s' % (ass, FONTDIR)


# ---------------- 录屏里要遮掉的小区域 ----------------

def clean_of(vid):
    c = CLEAN / (Path(vid).stem + '.mp4')
    return c if (vid in DELOGO and c.exists()) else find_src(vid)


def build_clean():
    """DELOGO 里列了的录屏先 delogo 一遍存 work/clean/，源文件不动。"""
    CLEAN.mkdir(parents=True, exist_ok=True)
    for vid, (x, y, w, h) in DELOGO.items():
        src = find_src(vid)
        if not src:
            continue
        out = CLEAN / (Path(vid).stem + '.mp4')
        sig = CLEAN / (Path(vid).stem + '.json')
        key = json.dumps([x, y, w, h, src.stat().st_size, src.stat().st_mtime_ns])
        if out.exists() and sig.exists() and sig.read_text(encoding='utf-8') == key:
            continue
        run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-i', str(src),
             '-vf', 'delogo=x=%d:y=%d:w=%d:h=%d' % (x, y, w, h), '-an', '-c:v', 'libx264', '-crf', '14',
             '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-r', str(FPS), str(out)])
        sig.write_text(key)
        log('clean %s → delogo %d,%d %dx%d' % (src.name, x, y, w, h))


# ---------------- 音频：人声 + BGM（侧链避让） ----------------

def build_fore(parts):
    """前景声 = 口播（−3 dB）+ 现场原声。say=[] 的镜头留原声：切低频、轻降噪，平均音量拉到 −32 dB，
    咔哒声限幅到 −7 dBFS；没有动作声的镜头（峰值低于 −30）只加 8 dB，免得放大底噪。"""
    nat = WORK / 'nat'
    nat.mkdir(parents=True, exist_ok=True)
    files, pcm = [], ['-ar', '48000', '-ac', '2', '-c:a', 'pcm_s16le']
    for i, p in enumerate(parts):
        s, d, out = p['spec'], p['frames'] / FPS, nat / ('%02d.wav' % i)
        src, t0 = s.get('snd') or (s.get('src'), s.get('t0') or 0.0)
        f = find_src(src) if not s.get('mute') and s.get('say') == [] and (s.get('snd') or s.get('t1') is None) else None
        f = f if f and has_audio(f) else None
        if f and f.resolve().stem in CFG.get('FORBID_AUDIO', ()):
            raise ValueError(f'{src} 原声禁止使用，改用 snd 或 mute=True')
        if f:
            inp, af = ['-ss', '%.3f' % t0, '-t', '%.3f' % d, '-i', str(f), '-map', '0:a:0'], 'highpass=f=90,afftdn=nr=10:nf=-45'
            vd = run([FF, '-nostdin', '-hide_banner'] + inp + ['-af', af + ',volumedetect', '-f', 'null', '-'])
            mean, pk = (float(re.findall(k + r'_volume: (-?[\d.]+) dB', vd)[-1]) for k in ('mean', 'max'))
            gain = min(22 if pk > -30 else 8, -32 - mean) + s.get('nat_db', 0)
            af += ',volume=%.1fdB,alimiter=limit=0.45:level=0:attack=1:release=60,apad,atrim=0:%.3f,afade=t=in:d=0.05,afade=t=out:st=%.3f:d=0.08' % (gain, d, d - 0.08)
            run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error'] + inp + ['-af', af] + pcm + [str(out)])
        else:
            run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
                 '-t', '%.3f' % d] + pcm + [str(out)])
        files.append(out)
    lst, fore, voice = nat / 'list.txt', WORK / 'fore.wav', find_src(VOICE)
    lst.write_text(''.join("file '%s'\n" % f.resolve() for f in files), encoding='utf-8')
    inp = ['-f', 'concat', '-safe', '0', '-i', str(lst)]
    if voice:
        fc = ('[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=%.2fdB,apad[v];'
              '[0:a][v]amix=inputs=2:duration=first:normalize=0' % VOICE_GAIN_DB)
        inp += ['-i', str(voice), '-filter_complex', fc]
    run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error'] + inp + pcm + [str(fore)])
    return fore


def music_envelope(parts):
    """duck=[(镜内秒, 降低 dB, 半宽秒)]，平滑进出，重叠处取较大衰减。"""
    level = '0'
    for p in parts:
        for at, db, span in p['spec'].get('duck', []):
            if not (0 <= at < p['frames']/FPS and 0 < db <= 30 and span >= .05):
                raise ValueError(f"{p['id']} 音乐避让参数有误")
            level = f"max({level},{db}*max(0,1-abs(t-{p['start']+at:.5f})/{span}))"
    return f",volume='pow(10,-({level})/20)':eval=frame" if level != '0' else ''


def build_audio(parts=None):
    """口播 −3 dB、音乐 BGM_GAIN_DB（循环铺满、淡入淡出）、立体声；音乐用人声做侧链避让；
    amix normalize=0；两遍 loudnorm 回 −16 LUFS。人声里已经混进现场原声（build_fore）。没口播 → 原声 + 音乐；没 BGM → 没有音乐。"""
    final = WORK / 'audio_final.wav'
    fore, voice, bgm = build_fore(parts or PARTS), find_src(VOICE), find_src(BGM)
    if not voice and not bgm:
        return fore, None, None
    has_voice, voice = bool(voice), fore
    vcomm = ('[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=0:%.3f' % TOTAL_DUR)
    raw, mstem, vstem = WORK / 'mix_raw.wav', WORK / 'music_stem.wav', WORK / 'voice_stem.wav'
    pcm = ['-ar', '48000', '-c:a', 'pcm_s16le']
    if bgm:
        fade_in = min(BGM_FADE_IN, TOTAL_DUR / 2)
        fade_out = min(BGM_FADE_OUT, TOTAL_DUR / 2)
        mcomm = ('[1:a]atrim=0:%.3f,afade=t=in:st=0:d=%.2f,afade=t=out:st=%.2f:d=%.2f,'
                 'aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=%.2fdB'
                 % (TOTAL_DUR, fade_in, TOTAL_DUR - fade_out, fade_out, BGM_GAIN_DB))
        fc = (mcomm + music_envelope(parts or PARTS) + '[mus];' + vcomm + ',asplit=3[sc][vox][v2];'
              '[mus][sc]sidechaincompress=%s,asplit=2[duck][d2];'
              '[vox][duck]amix=inputs=2:duration=first:normalize=0[o]' % BGM_DUCK)
        run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-i', str(voice),
             '-stream_loop', '-1', '-i', str(bgm), '-filter_complex', fc,
             '-map', '[o]'] + pcm + [str(raw), '-map', '[d2]'] + pcm + [str(mstem), '-map', '[v2]'] + pcm
            + [str(vstem)])
    else:
        log('audio: 没有 %s → 只有人声' % BGM)
        run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-i', str(voice),
             '-filter_complex', vcomm + '[o]', '-map', '[o]'] + pcm + [str(raw)])
        mstem = vstem = None
    out = run([FF, '-nostdin', '-hide_banner', '-v', 'info', '-i', str(raw),
               '-af', 'loudnorm=I=%d:TP=%.1f:LRA=11:print_format=json' % (LOUD_I, LOUD_TP), '-f', 'null', '-'])
    j = json.loads(out[out.rindex('{'):out.rindex('}') + 1])
    f2 = ('loudnorm=I=%d:TP=%.1f:LRA=11:measured_I=%s:measured_TP=%s:measured_LRA=%s:'
          'measured_thresh=%s:offset=%s:linear=true,'
          'alimiter=limit=0.63:level=0:attack=1:release=60'   # 咔哒声压成 AAC 会冲高 2.5 dB，先压到 −4
          % (LOUD_I, LOUD_TP, j['input_i'], j['input_tp'], j['input_lra'], j['input_thresh'], j['target_offset']))
    run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-i', str(raw), '-af', f2] + pcm + [str(final)])
    log('audio: mix 输入 %s LUFS / %s dBTP → %s' % (j['input_i'], j['input_tp'], final))
    return (final, mstem, vstem) if has_voice else (final, None, None)


def audio_checks(music_stem, voice_stem, ref_video):
    """最后一镜（有旁白）音乐比人声低多少 dB（目标约 5 dB）、成片响度/真峰。"""
    I, pk = ebur128(ref_video)
    res = dict(lufs=I, true_peak=pk)
    if music_stem:
        speech = [p for p in PARTS if p['spec'].get('say')]
        if not speech:
            return res
        last = speech[-1]
        st, d = last['start'], last['end'] - last['start']
        v, m = ebur128(voice_stem, st, d)[0], ebur128(music_stem, st, d)[0]
        res.update(voice_speech=v, music_speech=m, music_below_voice=round(v - m, 1))
    return res


# ---------------- 拼接 & 转场 ----------------

def concat(files, out):
    lst = WORK / ('concat_%s.txt' % out.stem)
    lst.write_text(''.join("file '%s'\n" % Path(f).resolve() for f in files), encoding='utf-8')
    run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-f', 'concat', '-safe', '0',
         '-i', str(lst), '-c', 'copy', '-an', str(out)])


def trim_frames(src, start, end, out):
    run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-i', str(src),
         '-vf', 'trim=start_frame=%d:end_frame=%d,setpts=PTS-STARTPTS,format=yuv420p' % (start, end),
         '-frames:v', str(end - start), '-r', str(FPS), '-an'] + X264 + [str(out)])


def make_trans(a_clip, a_frames, b_clip, b_frames, trans, body):
    """A 已经完整播放。仅延续最后一帧，B 的前六帧按原时间渐入。"""
    fc = (f'[0:v]trim=start_frame={a_frames-1}:end_frame={a_frames},'
          'setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=5[a];'
          '[1:v]trim=end_frame=6,setpts=PTS-STARTPTS[b];'
          "[a][b]blend=all_expr='A*(6-N)/6+B*N/6',format=yuv420p")
    run([FF, '-y', '-hide_banner', '-nostdin', '-v','error', '-i',str(a_clip), '-i',str(b_clip),
         '-filter_complex',fc,'-frames:v','6','-r',str(FPS),'-an'] + X264 + [str(trans)])
    trim_frames(b_clip, 6, b_frames, body)


def assemble(parts, clips, out, prefix):
    """按段号变化插淡化，其余硬切，拼成无字幕整片。"""
    seq = []
    for i, p in enumerate(parts):
        c = clips[i]
        if i and p['spec'].get('fade', p['seg'] != parts[i - 1]['seg']):
            a = clips[i - 1]
            key = hashlib.sha256(f'{a.name}/{c.name}/{CLIP_REV}'.encode()).hexdigest()[:20]
            trans, body = CLIPS / f'{prefix}t_{key}.mp4', CLIPS / f'{prefix}b_{key}.mp4'
            if not (trans.exists() and body.exists()):
                ta, tb = trans.with_suffix('.tmp.mp4'), body.with_suffix('.tmp.mp4')
                make_trans(a, parts[i - 1]['frames'], c, p['frames'], ta, tb)
                ta.replace(trans)
                tb.replace(body)
            seq += [trans, body]
        else:
            seq.append(c)
    concat(seq, out)
    d = float(probe(out)['format']['duration'])
    assert abs(d - TOTAL_DUR) < 0.05, '%s 时长 %.3f ≠ %.3f' % (out.name, d, TOTAL_DUR)


# ---------------- 自查 ----------------

def probe(path):
    p = subprocess.run([PROBE, '-v', 'error', '-show_entries', 'format=duration,size',
                        '-show_entries', 'stream=codec_type,width,height,r_frame_rate,duration',
                        '-of', 'json', str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return json.loads(p.stdout)


def has_audio(path):
    return any(s['codec_type'] == 'audio' for s in probe(path)['streams'])


def check_env():
    """缺东西就说清楚缺什么，不要等渲染到一半才报错。"""
    for x in (FF, PROBE):
        if not shutil.which(x):
            sys.exit('找不到 %s，先装 ffmpeg' % x)
    have = subprocess.run([FF, '-hide_banner', '-filters'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
    miss = [x for x in ('ass', 'drawtext', 'loudnorm', 'blend', 'zoompan') if not re.search(r'\s%s\s' % x, have)]
    if miss:
        sys.exit('这个 ffmpeg 缺滤镜 %s。换一个带 libass 和 libfreetype 的完整版，或者用 FFMPEG= 指过去' % '、'.join(miss))


def ebur128(path, ss=None, t=None):
    cmd = [FF, '-nostdin', '-hide_banner', '-v', 'info']
    if ss is not None:
        cmd += ['-ss', str(ss), '-t', str(t)]
    cmd += ['-i', str(path), '-map', '0:a:0', '-af', 'ebur128=peak=true', '-f', 'null', '-']
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    ms = re.findall(r'I:\s*(-?\d+(?:\.\d+)?)\s*LUFS', p.stderr)
    pk = re.findall(r'Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS', p.stderr)
    return (float(ms[-1]) if ms else None), (float(pk[-1]) if pk else None)


def blackdetect(path):
    p = subprocess.run([FF, '-nostdin', '-hide_banner', '-v', 'info', '-i', str(path),
                        '-vf', 'blackdetect=d=0.3:pix_th=0.10', '-an', '-f', 'null', '-'],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return re.findall(r'black_start:([\d.]+) black_end:([\d.]+)', p.stderr)


def contact_sheet(video, out_png, vertical):
    """按实际帧号等距取样，一次解码，含首尾帧。"""
    width, height, grid = (270,480,'10x6') if vertical else (480,270,'6x10')
    n = fr(TOTAL_DUR)
    indices = sorted({round(i*(n-1)/59) for i in range(60)})
    select = '+'.join(f'eq(n,{i})' for i in indices)
    graph = (f"select='{select}',scale={width}:{height},"
             f"drawtext=fontfile={FONT_BOLD}:text='%{{pts}}':fontsize=23:fontcolor=white:"
             f"box=1:boxcolor=black@0.6:boxborderw=6:x=10:y=10,"
             f"tile={grid}:nb_frames={len(indices)}:padding=4:margin=6:color=0x1f1f1f")
    run([FF, '-y','-hide_banner','-nostdin','-v','error','-i',str(video),
         '-vf',graph,'-frames:v','1',str(out_png)])
    if not out_png.is_file():
        raise ValueError(f'抽帧失败 {video}')


# ---------------- 镜头表 → 切片计划 ----------------

def sources(spec):
    k = spec['kind']
    if k == 'chart':
        return [en_img(spec['img'])]
    if k == 'split':
        return [spec['left'], spec['right']]
    return [spec['src']]


def plan_parts(shots=None):
    """时长：本镜和下一镜都填了 at → 用口播时间差；否则用估计 dur。"""
    shots = SHOTS if shots is None else shots
    ids = [s['id'] for s in shots]
    if not ids or len(set(ids)) != len(ids) or any(not re.fullmatch(r'[\w-]+', i) for i in ids):
        raise ValueError('请检查镜号，不能为空、重复或含路径')
    parts, cursor = [], 0
    for i, s in enumerate(shots):
        nxt = shots[i + 1] if i + 1 < len(shots) else None
        dur = (nxt['at'] - s['at']) if (s.get('at') is not None and nxt and nxt.get('at') is not None) else s['dur']
        n = fr(dur)
        assert n > 12, '%s 太短（%d 帧）' % (s['id'], n)      # 段间淡化要吃 6 帧
        spec = dict(s)
        for lab in (spec.get('label'), spec.get('label_en')):
            if lab:
                assert any(lab[1] in ln for ln in lab[0]), '%s 的黄底关键词不在标签里：%r' % (s['id'], lab)
        if spec.get('label'):          # 标签也是双语，主语言在上、标黄
            if not spec.get('label_en'):
                raise SystemExit('%s 有 label 但没有 label_en' % s['id'])
            a, b = (spec['label_en'], spec['label']) if EN else (spec['label'], spec['label_en'])
            spec['label'] = (a[0] + b[0], a[1])
        missing = [x for x in sources(spec) if not find_src(x)]
        parts.append(dict(id=s['id'], seg=s['seg'], kind=s['kind'], spec=spec, frames=n, missing=missing,
                          start=cursor / FPS, end=(cursor + n) / FPS,
                          dev=(round(cursor / FPS - s['at'], 2) if s.get('at') is not None else None)))
        cursor += n
    imgs = [x['spec']['img'] for x in parts if x['kind'] == 'chart']
    assert len(imgs) == len(set(imgs)), '同一张图出现了两次：%s' % imgs
    for p in parts:
        st = [(str(f), f.stat().st_size, f.stat().st_mtime_ns) if f else None
              for f in (find_src(x) for x in sources(p['spec']))]
        look = {k: v for k, v in p['spec'].items() if k not in ('say', 'sub_en', 'snd', 'nat_db', 'duck', 'mute', 'rings_h', 'rings_v', 'sub_y_h', 'sub_y_v', 'fade')}   # 改文案不重渲画面
        blob = json.dumps([look, p['frames'], p['missing'], st, PREVIEW, DELOGO, CLIP_REV],
                          sort_keys=True, ensure_ascii=False, default=str)
        p['key'] = hashlib.md5(blob.encode()).hexdigest()[:10]
    return parts


def overlaps(parts):
    """同一条素材的入出点有没有重叠（重复画面）。入点没填（t0=None 按 0 算）的也会报，提醒去填。"""
    seen, warn = {}, []
    for p in parts:
        s = p['spec']
        segs = ([(s['left'], s.get('left_t0'), s.get('left_t1')), (s['right'], s.get('right_t0'), s.get('right_t1'))]
                if p['kind'] == 'split' else [(s['src'], s.get('t0'), s.get('t1'))] if p['kind'] == 'real' else [])
        for src, t0, t1 in segs:
            if not find_src(src):
                continue
            a = t0 or 0.0
            b = t1 if t1 is not None else a + p['frames'] / FPS
            for oid, oa, ob in seen.get(src, []):
                if a < ob and oa < b:
                    warn.append('%s 和 %s 用了 %s 的同一段（%.1f–%.1f vs %.1f–%.1f）' % (p['id'], oid, src, a, b, oa, ob))
            seen.setdefault(src, []).append((p['id'], a, b))
    return warn


def table_md(parts):
    md = ['| 镜 | 段 | 起 | 止 | 时长 | 类型 | 素材 | 入出点 | 状态 | 口播 at 偏差 |',
          '|---|---|---|---|---|---|---|---|---|---|']
    for p in parts:
        s = p['spec']
        src = ' + '.join(sources(s))
        if p['kind'] == 'split':
            io = 'L %s / R %s' % (s.get('left_t0'), s.get('right_t0'))
        elif p['kind'] == 'real':
            io = '%s–%s' % (s.get('t0'), s.get('t1') if s.get('t1') is not None else '1×')
        else:
            io = '推近 %d%%' % s.get('kb', 4)
        md.append('| %s | %d | %.1f | %.1f | %.1f | %s | %s | %s | %s | %s |'
                  % (p['id'], p['seg'], p['start'], p['end'], p['frames'] / FPS, p['kind'], src, io,
                     '**占位**' if p['missing'] else '有', '' if p['dev'] is None else '%+.2f' % p['dev']))
    return md


PARTS = plan_parts()
TOTAL_DUR = PARTS[-1]['end']


# ---------------- 主流程 ----------------

def file_hash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def fingerprint():
    paths = [CONFIG, Path(__file__), PROJECT / '剪辑/build.py']
    for sub in ('素材/实拍', '素材/录屏', '素材/口播', '素材/音乐', '图片'):
        paths.extend(sorted(p for p in (PROJECT / sub).rglob('*') if p.is_file() and
                            p.suffix.lower() in ('.mov','.mp4','.wav','.mp3','.srt','.ttf','.otf','.png','.jpg','.mkv','.m4a')))
    entries = [(p.name if i < 3 else str(p.relative_to(PROJECT)), file_hash(p) if i < 3 else
                (p.stat().st_size, p.stat().st_mtime_ns)) for i,p in enumerate(paths)]
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def main():
    check_env()
    stamp = fingerprint()
    for d in (WORK, CLIPS, TXT, SHEET, PNG, OUT, OUT / '检查'):
        d.mkdir(parents=True, exist_ok=True)
    parts = PARTS
    ph = [p['id'] for p in parts if p['missing']]
    log('总长 %.2f s，%d 镜；占位 %d 镜：%s' % (TOTAL_DUR, len(parts), len(ph), ph))
    for w in overlaps(parts):
        log('⚠ 画面重复：' + w)

    if not PREVIEW and (ph or overlaps(parts)):
        raise ValueError('正式版不能有占位或重复片段')
    for p in parts:
        if p['spec'].get('snd') and not find_src(p['spec']['snd'][0]):
            raise ValueError(f"{p['id']} 替换音轨缺失")
    build_clean()
    for vid, (x, y, w, h) in DELOGO.items():
        if find_src(vid):
            log('遮盖 %s：%d,%d %dx%d，抽帧确认盖干净了' % (vid, x, y, w, h))

    audio_final, mstem, vstem = build_audio()

    # 1) 横版逐镜
    hclips = []
    for i, p in enumerate(parts):
        out = CLIPS / ('h_%s_%s.mp4' % (p['id'], p['key']))
        if not out.exists():
            tmp = out.with_suffix('.tmp.mp4')
            run(render_h(p, tmp))
            tmp.replace(out)
        hclips.append(out)
        log('横 %d/%d %s %d 帧%s' % (i + 1, len(parts), p['id'], p['frames'], '（占位）' if p['missing'] else ''))
    h_nosub = WORK / ('h_nosub%s.mp4' % SUFFIX)
    assemble(parts, hclips, h_nosub, 'h')

    # 2) 竖版逐镜
    vclips = []
    vkey = 'full1'   # 竖版版式版本：改 render_v 就换一个值，旧切片自动作废
    for i, (p, hc) in enumerate(zip(parts, hclips)):
        out = CLIPS / ('v_%s_%s%s.mp4' % (p['id'], p['key'], vkey))
        if not out.exists():
            tmp = out.with_suffix('.tmp.mp4')
            run(render_v(p, hc, tmp))
            tmp.replace(out)
        vclips.append(out)
        log('竖 %d/%d %s' % (i + 1, len(parts), p['id']))
    v_nosub = WORK / ('v_nosub%s.mp4' % SUFFIX)
    assemble(parts, vclips, v_nosub, 'v')

    # 3) 字幕 + 成片
    outs, records = {}, {}
    for tag, nosub, srt, (pw, ph_) in (
            ('横版', h_nosub, SUB_H, (W, H)),
            ('竖版', v_nosub, SUB_V, (VW, VH))):
        f = find_src(srt)
        if f and find_src(VOICE):
            f2 = find_src(SUB_2)
            assert f2, '字幕要双语，缺 %s' % SUB_2
            cues = pair_cues(srt_parse(f, r'\N' if (EN or tag == '竖版') else ' '), srt_parse(f2, ' '))
        else:
            cues = placeholder_cues(parts)
            log('%s：没有 %s → 用镜头表里的字幕' % (tag, srt))
        if not PREVIEW:
            if find_src(VOICE) and not f:
                raise ValueError('口播版缺少字幕文件')
            if not find_src(VOICE) and any(bool(x.get('sub')) != bool(x.get('sub_en')) for x in SHOTS):
                raise ValueError('镜头表缺中英文配对字幕')
            if not cues or any(not a.strip() or not b.strip() for _, _, a, b in cues):
                raise ValueError('缺双语字幕或时间轴无法配对')
        ass = WORK / ('subs_%s%s.ass' % ('h' if tag == '横版' else 'v', SUFFIX))
        n = write_ass(cues, ass, pw, ph_)
        name = ('占位粗剪_%s%s.mp4' % (tag, SUFFIX)) if PREVIEW else (TITLE + '_%s%s.mp4' % (tag, SUFFIX))
        dst = OUT / name
        vf = ass_vf(ass)
        if PREVIEW:
            enc = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-c:a', 'aac', '-b:a', '96k']
        else:
            enc = ['-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-c:a', 'aac', '-b:a', '192k']
        run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-i', str(nosub), '-i', str(audio_final),
             '-vf', vf, '-map', '0:v:0', '-map', '1:a:0', '-t', '%.3f' % TOTAL_DUR, '-pix_fmt', 'yuv420p',
             '-r', str(FPS)] + enc + ['-ar', '48000', '-ac', '2', '-movflags', '+faststart', str(dst)])
        outs[tag] = dst
        records[tag] = dict(file=dst.name, sha256=file_hash(dst), cues=n,
                            primary='en' if EN else 'zh', subtitles=file_hash(ass))
        log('%s done（%d 条字幕）: %s' % (tag, n, dst))

    # 4) 自查 + 报告
    md = ['# ' + TITLE + ' · %s自查' % ('占位粗剪 ' if PREVIEW else ''), '',
          '- 总长 %.2f s ｜ %d 镜 ｜ 占位 %d 镜' % (TOTAL_DUR, len(parts), len(ph))]
    for tag, f in outs.items():
        pr = probe(f)
        vst = [s for s in pr['streams'] if s['codec_type'] == 'video'][0]
        I, pk = ebur128(f)
        md.append('- %s：%s ｜ %.3f s ｜ %.1f MB ｜ %sx%s ｜ I=%s LUFS ｜ 真峰 %s ｜ 黑场 %s'
                  % (tag, f.name, float(pr['format']['duration']), int(pr['format']['size']) / 1e6,
                     vst['width'], vst['height'], I, pk, blackdetect(f) or '无'))
        contact_sheet(f, OUT / '检查' / (f.stem + '_检查.png'), tag == '竖版')
    if mstem:
        a = audio_checks(mstem, vstem, outs['横版'])
        if 'music_below_voice' in a:
            md.append('- 最后一段口播所在镜头的前景与音乐相差 %s LU' % a['music_below_voice'])
    md += ['', '## 画面重复'] + (['- ' + w for w in overlaps(parts)] or ['- 无']) + ['', '## 镜头表'] + table_md(parts)
    (OUT / ('report%s.md' % SUFFIX)).write_text('\n'.join(md) + '\n', encoding='utf-8')
    if stamp != fingerprint():
        raise RuntimeError('渲染期间输入已改变，重新构建')
    manifest = OUT / f'render{SUFFIX}.json'
    tmp = manifest.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(version=VER, project=PROJECT.name, stamp=stamp, preview=PREVIEW,
                                  duration=TOTAL_DUR, files=records), ensure_ascii=False, indent=2))
    tmp.replace(manifest)
    log('ALL DONE → %s' % OUT)


# ---------------- 冒烟测试 ----------------

def selftest():
    """不需要真素材：造测试视频和图片，跑实拍/快放/分屏/无声录屏/图片/占位/竖版/淡化/拼接/字幕。"""
    global SRC
    SRC = WORK / 'selftest_src'
    for d in (WORK, CLIPS, TXT, PNG, SRC / '素材/实拍', SRC / '素材/录屏', SRC / '图片'):
        d.mkdir(parents=True, exist_ok=True)
    run([FF, '-y', '-hide_banner', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=3840x2160:r=30:d=4', '-f', 'lavfi', '-i', 'sine=f=440:d=4',
         '-c:v', 'libx264', '-preset', 'ultrafast', str(SRC / '素材/实拍/T_test.MOV')])
    run([FF, '-y', '-hide_banner', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=1920x1080:r=30:d=2',
         '-c:v', 'libx264', '-preset', 'ultrafast', str(SRC / '素材/录屏/T_rec.mp4')])
    run([FF, '-y', '-hide_banner', '-v', 'error', '-f', 'lavfi', '-i', 'smptebars=s=1920x1080',
         '-frames:v', '1', str(SRC / '图片/T_图.png')])
    assert find_src(V('T_test')).suffix == '.MOV'            # 扩展名不限
    shots = [
        dict(id='A', seg=1, say=[], dur=9.0, at=0.0, kind='real', src=V('T_test'), t0=0.5, rings_h=[(.2, .8, 400, 300, 480, 300, 64)],
             label=(['测试标签 10 倍'], '10 倍'), label_en=(['test 10x'], '10x'), sub='第一句，测试', sub_en='First line, a test'),
        dict(id='B', seg=1, dur=1.0, at=1.0, kind='real', src=V('T_test'), t0=0.0, t1=4.0, sub='快放'),
        dict(id='C', seg=2, dur=1.0, kind='split', left=V('T_test'), right='素材/录屏/T_rec.mp4',
             label=(['分屏'], '分屏'), label_en=(['split'], 'split')),
        dict(id='C2', seg=2, dur=1.0, kind='real', src='素材/录屏/T_rec.mp4', t0=0.5, say=[], sub='录屏没有声音'),
        dict(id='D', seg=2, dur=1.0, kind='chart', img='图片/T_图.png', sub='图片'),
        dict(id='E', seg=3, dur=1.0, kind='real', src=V('T_没有'), note='占位测试：缺素材', sub='占位'),
    ]
    parts = plan_parts(shots)
    assert [p['frames'] for p in parts] == [30] * 6, [p['frames'] for p in parts]   # A 用 at 差（不是 dur 9）
    assert parts[-1]['missing'] == [V('T_没有')] and not parts[0]['missing']
    assert overlaps(parts), '入出点重叠应该被报出来'
    global TOTAL_DUR
    TOTAL_DUR = parts[-1]['end']
    hc, vc = [], []
    for p in parts:
        h = CLIPS / ('st_h_%s.mp4' % p['id'])
        v = CLIPS / ('st_v_%s.mp4' % p['id'])
        run(render_h(p, h))
        run(render_v(p, h, v))
        hc.append(h)
        vc.append(v)
    for c in hc + vc:
        assert int(subprocess.run([PROBE, '-v', 'error', '-count_frames', '-select_streams', 'v:0',
                                   '-show_entries', 'stream=nb_read_frames', '-of', 'csv=p=0', str(c)],
                                  stdout=subprocess.PIPE, text=True).stdout.strip()) == 30, c
    for f in CLIPS.glob('st*_t_*.mp4'):
        f.unlink()
    for f in CLIPS.glob('st*_b_*.mp4'):
        f.unlink()
    assemble(parts, hc, CLIPS / 'st_h.mp4', 'sth')
    assemble(parts, vc, CLIPS / 'st_v.mp4', 'stv')
    assert sub_lines('smiley', 115, '第一次自己画的 PCB 终于到货了', 820)[1] == ['第一次自己画的', 'PCB 终于到货了']
    assert len(sub_lines('smiley', 115, '左边这块是好的，右边这块不通电', 820)[1]) == 2
    assert pair_cues([(0, 2, '甲'), (2, 4, '乙')], [(0.1, 2.1, 'a'), (2.1, 4, 'b')]) == [(0, 2, '甲', 'a'), (2, 4, '乙', 'b')]
    for k in SUB_STYLES:
        write_ass(placeholder_cues(parts), WORK / 'st.ass', VW, VH, style=k)
    audio, _, _ = build_audio(parts)
    run([FF, '-y', '-hide_banner', '-nostdin', '-v', 'error', '-i', str(CLIPS / 'st_v.mp4'), '-i', str(audio),
         '-vf', ass_vf(WORK / 'st.ass'), '-t', '%.3f' % TOTAL_DUR, '-c:v', 'libx264', '-preset', 'ultrafast',
         '-c:a', 'aac', str(CLIPS / 'st_final.mp4')])
    d = float(probe(CLIPS / 'st_final.mp4')['format']['duration'])
    assert abs(d - 6.0) < 0.1, d
    log('SELFTEST OK（%d 镜、%.2f s）' % (len(parts), d))


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        import tempfile
        check_env()
        with tempfile.TemporaryDirectory(prefix='make-video-test-') as test:
            WORK = Path(test)
            CLIPS, TXT, PNG, CLEAN = (WORK / x for x in ('clips','txt','png','clean'))
            selftest()
    elif '--plan' in sys.argv:
        print('\n'.join(['总长 %.2f s' % TOTAL_DUR] + table_md(PARTS) + ['⚠ ' + w for w in overlaps(PARTS)]))
    elif len(sys.argv) == 1:
        main()
    else:
        raise SystemExit('使用 --plan、--selftest 或无参数渲染')
