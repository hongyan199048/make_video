#!/usr/bin/env python3
"""文案机检：只查硬规则，不评价文笔。阈值见 工作目录/规范/文案规范.md。

  python3 check_copy.py 工作目录/项目/01_xxx/文案.md
  python3 check_copy.py --selftest

查什么：两节齐全、字数、话题数、结尾有没有下一步、日期个数、来源行号和引文对不对得上素材包、
脚本（剪辑/分镜.md）每镜齐不齐、总长和定好的时长差多少、有没有手机号/邮箱/IP/价格/订单号/禁写词、还剩几处【待补】。
全过退出码 0，有一项不过就是 1。
"""
import re
import sys
from pathlib import Path

RULES = {'中文版': [('标题', 'chars', 1, 20), ('简介', 'chars', 150, 300), ('话题', 'topics', 3, 5)],
         'English': [('title', 'raw', 1, 70), ('description', 'words', 80, 200)]}
MAIN = {'中文版': '简介', 'English': 'description'}
END = {'中文版': ['下一步', '接下来', '下一条', '下一版', '下次', '还没', '？', '?'], 'English': ['next', 'Next', 'still', '?']}
X_LEAD = 250                 # X 单条 280，链接占 23 + 1 个空格
SHOT_MAX, TOTAL_MAX, LEN_TOL, DATE_MAX = 15, 240, 0.2, 3
DATES = [r'(?<![A-Za-z0-9])(?:1[0-2]|0?[1-9])-(?:3[01]|[12]\d|0?[1-9])(?![0-9])', r'(?:1[0-2]|0?[1-9])月(?:3[01]|[12]\d|0?[1-9])日',
         r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}\b']
BAN = [('手机号', r'(?<!\d)1[3-9]\d{9}(?!\d)'), ('邮箱', r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+'),
       ('IP 地址', r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])'), ('订单号', r'订单号|订单\s*[A-Za-z]{1,2}\d+')]
PRICE = r'(?:¥|￥|\$|RMB|CNY|USD)\s*\d[\d,.]*|\d[\d,.]*\s*(?:元|块钱|RMB|CNY|USD)'
PLAN, PLAN_WORD = re.compile(r'计划|首批|打样\s*\d+\s*台'), re.compile(r'计划|打算|准备|预计')


def split_sections(text):
    out, cur = {}, None
    for ln in text.splitlines():
        m = re.match(r'^##\s+(.+?)\s*$', ln)
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur:
            out[cur].append(ln)
    return out


def parse_fields(lines):
    """- 字段名：值，后面缩进的行接到上一个字段。"""
    f, name = {}, None
    for ln in lines:
        m = re.match(r'^[-*]\s*([^\s：:]{1,16})\s*[：:]\s?(.*)$', ln)
        if m:
            name = m.group(1)
            f[name] = m.group(2).strip()
        elif name and ln.strip():
            f[name] = (f[name] + '\n' + ln.strip()).strip()
    return f


def measure(kind, v):
    return {'chars': lambda: len(re.sub(r'\s+', '', v)), 'raw': lambda: len(re.sub(r'\s+', ' ', v.strip())),
            'words': lambda: len(v.split()), 'topics': lambda: len(re.findall(r'#[^\s#]+', v))}[kind]()


def script_rows(md):
    head, out = None, []
    for ln in md.splitlines():
        if ln.startswith('|'):
            c = [x.strip() for x in ln.strip().strip('|').split('|')]
            if c[0] == '镜':
                head = c
            elif head and not set(c[0]) <= set('-:'):
                out.append(dict(zip(head, c)))
    return out


def check(text, script, pack, banned):
    """返回 [(过没过, 查什么, 说明)]。script / pack 没有就传 None。"""
    R, sec = [], split_sections(text)

    def add(ok, name, detail=''):
        R.append((bool(ok), name, detail))

    for s, rules in RULES.items():
        if s not in sec:
            add(False, '有「## %s」一节' % s)
            continue
        f = parse_fields(sec[s])
        for name, kind, lo, hi in rules:
            n = measure(kind, f.get(name, ''))
            unit = {'chars': '字', 'raw': '字符', 'words': '词', 'topics': '个'}[kind]
            add(lo <= n <= hi, '%s %s %d–%d %s' % (s, name, lo, hi, unit), '实际 %d' % n)
        para = [x for x in f.get(MAIN[s], '').split('\n') if x] or ['']
        add(any(w in para[-1] for w in END[s]), '%s 结尾有下一步或问题' % s, para[-1][:30])
        n = sum(len(re.findall(p, '\n'.join(sec[s]))) for p in DATES)
        add(n <= DATE_MAX, '%s 日期不超过 %d 个' % (s, DATE_MAX), '实际 %d' % n)
        if s == 'English':
            add(0 < len(para[0]) <= X_LEAD, 'English 第一段不超过 %d 字符（X 单独用）' % X_LEAD, '实际 %d' % len(para[0]))

    src = [x.strip() for x in sec.get('来源', []) if x.strip().startswith('-')]
    add(src, '有「## 来源」，逐条列出')
    add(pack is not None, '素材包找得到', '文案头部写「> 素材包：素材/素材包.md」，没有就先跑 gather.py')
    if pack is not None:
        lines = {int(a): b for a, b in re.findall(r'^L(\d{3,}): ?(.*)$', pack, re.M)}
        bad = []
        for e in src:
            nums = [int(x) for x in re.findall(r'L(\d{3,})', e)]
            body = [lines.get(n) for n in nums]
            if not nums or None in body:
                bad.append('行号不存在：' + e[:40])
                continue
            bad += ['引文对不上：' + q for q in re.findall(r'`([^`]+)`', e) if not any(q in b for b in body)]
            if any(PLAN.search(b) for b in body) and not all(PLAN_WORD.search(u) for u in re.findall(r'「([^」]+)」', e)):
                bad.append('还没发生的事要写成计划的口吻：' + e[:40])
        add(not bad, '来源和素材包对得上', '；'.join(bad[:3]))

    shots = script_rows(script or '')
    add(shots, '有脚本 剪辑/分镜.md', '先在 剪辑/ 里跑 python3 storyboard.py' if not shots else '%d 镜' % len(shots))
    if shots:
        miss = [x['镜'] for x in shots if not all(x.get(k) for k in ('画面', '要讲的点', '字幕', 'English 字幕'))]
        add(not miss, '每镜都有画面、要讲的点、中英字幕', ' '.join(miss))
        d = [float(re.search(r'[\d.]+', x['时长']).group()) for x in shots]
        add(max(d) <= SHOT_MAX, '单镜不超过 %d 秒' % SHOT_MAX, '最长 %.1f' % max(d))
        add(sum(d) <= TOTAL_MAX, '总长不超过 %d 秒' % TOTAL_MAX, '实际 %.0f' % sum(d))
        m = re.search(r'^>\s*时长[：:]\s*(\d+)\s*秒', text, re.M)
        add(m and abs(sum(d) - int(m.group(1))) <= int(m.group(1)) * LEN_TOL, '总长和定好的时长相差不超过 20%',
            '定的 %s 秒，实际 %.0f 秒' % (m.group(1) if m else '（头部没写）', sum(d)))

    every = text + '\n' + (script or '')
    for name, p in BAN:
        hit = re.findall(p, every)
        add(not hit, '没有%s' % name, ' '.join(hit[:3]))
    hit = re.findall(PRICE, every)
    if not re.search(r'^>\s*价格[：:]\s*可以写', text, re.M):
        add(not hit, '没有价格（要写就在头部加「> 价格：可以写」）', ' '.join(hit[:3]))
    hit = [w for w in banned if w in every]
    add(not hit, '没有禁写词', ' '.join(hit))
    n = every.count('【待补')
    add(not n, '没有【待补】', '还剩 %d 处' % n)
    return R


def run(path):
    path = Path(path).resolve()
    text, ep = path.read_text(encoding='utf-8'), path.parent
    m = re.search(r'素材包[：:]\s*([^\s｜|]+)', text)
    pack, script = ep / (m.group(1) if m else '没写'), ep / '剪辑/分镜.md'
    ban = ep.parent.parent / '规范/禁写词.txt'
    words = [w.strip() for w in ban.read_text(encoding='utf-8').splitlines()] if ban.exists() else []
    R = check(text, *(p.read_text(encoding='utf-8') if p.is_file() else None for p in (script, pack)),
              banned=[w for w in words if w and not w.startswith('#')])
    for ok, name, d in R:
        print('[%s] %s%s' % ('过' if ok else '不过', name, '：' + d if d else ''))
    bad = sum(not r[0] for r in R)
    print('结果：%s（%d 项，%d 项不过）' % ('不过' if bad else '通过', len(R), bad))
    return 1 if bad else 0


def selftest():
    zh, en = '第一块板子回来了，上电没反应。' * 11, 'word ' * 90
    good = ('> 时长：10 秒\n\n## 中文版\n- 标题：板子回来了\n- 简介：\n  %s\n  接下来要改图。\n- 话题：#a #b #c\n\n## English\n- title：Back\n'
            '- description：\n  Short lead.\n  %s\n  Next I fix it.\n\n## 来源\n- L001 ｜ `上电没反应` ｜ 用于：「上电没反应」\n' % (zh, en))
    script = '| 镜 | 时间 | 时长 | 画面 | 要讲的点 | 标签 | 字幕 | English 字幕 |\n|---|---|---|---|---|---|---|---|\n| S1 | 0 | 10.0s | 手 | 讲 | | 字 | en |\n'
    pack = 'L001: 上电没反应  ← a.md:1\n'
    bad = lambda *a: [n for ok, n, _ in check(*a) if not ok]
    assert bad(good, script, pack, ['某客户']) == [], bad(good, script, pack, ['某客户'])
    assert any('禁写词' in n for n in bad(good + '某客户', script, pack, ['某客户']))
    assert any('价格' in n for n in bad(good + '卖 48.1 元', script, pack, []))
    assert bad('> 价格：可以写\n' + good + '卖 48.1 元', script, pack, []) == []
    assert any('来源和' in n for n in bad(good, script, pack.replace('没', '有'), []))
    assert any('时长相差' in n for n in bad(good.replace('10 秒', '30 秒'), script, pack, []))
    assert any('要讲的点' in n for n in bad(good, script.replace('| en |', '|  |'), pack, []))
    assert any('脚本' in n for n in bad(good, None, pack, [])) and any('素材包' in n for n in bad(good, script, None, []))
    print('SELFTEST OK')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(selftest() if sys.argv[1] == '--selftest' else run(sys.argv[1]))
