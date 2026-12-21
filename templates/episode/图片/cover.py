#!/usr/bin/env python3
"""封面：实拍照片 + 大字。每期改 JOBS，再跑 python3 cover.py [名字里的几个字]。

这里给三种现成版式：top 字在上、bottom 大字在下、center 大字居中。要别的风格就照着加一个函数。
照片放 图片/ 里；画面主体别放在要压字的那一侧。"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
FONT = str(HERE.parent.parent.parent / '字体' / 'NotoSansSC-Black.otf')
YELLOW, WHITE, INK = '#FFD400', '#FFFFFF', '#0B1413'
V, F, W, T = (1080, 1440), (1440, 1080), (1920, 1080), (1080, 1920)

# (输出, 尺寸, 照片, 版式, 小字, 大字/黄字, 照片取景中心 0–1)
ZH, EN = ('【待补：上一行】', '【待补：重点】'), ('[first line]', '[key words]')
JOBS = [
    ('封面方案/A_字在上.png', V, '照片.jpg', 'top', *ZH, (0.5, 0.5)),
    ('封面方案/B_大字在下.png', V, '照片.jpg', 'bottom', *ZH, (0.5, 0.5)),
    ('封面方案/C_大字居中.png', V, '照片.jpg', 'center', *ZH, (0.5, 0.5)),
    # 选定以后再出齐（去掉行首的 #，版式换成选中的那个）
    # ('封面/小红书_抖音_3x4.png', V, '照片.jpg', 'top', *ZH, (0.5, 0.5)),
    # ('封面/B站_抖音_4x3.png', F, '照片.jpg', 'top', *ZH, (0.5, 0.5)),
    # ('封面/B站_16x9.png', W, '照片.jpg', 'top', *ZH, (0.5, 0.5)),
    # ('封面/YouTube_16x9_英文.png', W, '照片.jpg', 'top', *EN, (0.5, 0.5)),
    # ('封面/TikTok_9x16_英文.png', T, '照片.jpg', 'center', *EN, (0.5, 0.5)),
]


def font(text, size, maxw):
    """放不下就缩字。"""
    f = ImageFont.truetype(FONT, size)
    return f if f.getlength(text) <= maxw else ImageFont.truetype(FONT, int(size * maxw / f.getlength(text)))


def shade(im, top, depth=0.45):
    """压字那一侧加一层渐变暗影，字才看得清。"""
    w, h = im.size
    g = Image.new('L', (1, h))
    for y in range(h):
        d = (y if top else h - 1 - y) / (h * depth)
        g.putpixel((0, y), int(210 * max(0.0, 1 - d)))
    im.paste(Image.new('RGB', im.size, (6, 20, 22)), mask=g.resize((w, h)))


def draw(size, photo, style, small, big, center):
    im = ImageOps.fit(ImageOps.exif_transpose(Image.open(HERE / photo)).convert('RGB'), size, Image.LANCZOS, centering=center)
    w, h = size
    pad, unit = int(w * 0.055), min(w, h)
    top = pad + max(0, (h - w * 4 // 3) // 2)      # 9:16 的字放进中间 3:4，TikTok 主页格子只露那一块
    shade(im, style != 'bottom')
    d = ImageDraw.Draw(im)
    s = font(small, int(unit * (0.13 if style == 'top' else 0.08)), w - 2 * pad)
    b = font(big, int(unit * (0.13 if style == 'top' else 0.24)), w - 2 * pad)
    if style == 'top':
        d.text((pad, top), small, font=s, fill=WHITE)
        d.text((pad, top + s.size * 1.2), big, font=b, fill=YELLOW)
    elif style == 'bottom':
        d.text((pad, h - top), big, font=b, fill=YELLOW, anchor='ld')
        d.text((pad, h - top - b.size * 1.35), small, font=s, fill=WHITE, anchor='ld')
    else:
        d.text((w / 2, top), small, font=s, fill=WHITE, anchor='ma')
        d.text((w / 2, top + s.size * 1.4), big, font=b, fill=YELLOW, anchor='ma')
    return im


if __name__ == '__main__':
    for out, *job in JOBS:
        if len(sys.argv) > 1 and sys.argv[1] not in out:
            continue
        (HERE / out).parent.mkdir(exist_ok=True)
        draw(*job).save(HERE / out)
        print(out)
