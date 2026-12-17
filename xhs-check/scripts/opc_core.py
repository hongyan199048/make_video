"""xhs-check 共用内核：字幕解析、OCR、文档特征、规则引擎、同源指纹与案例库读写。

只用 Python 标准库；画面动态依赖 ffmpeg，内置 OCR 依赖 macOS Vision（swiftc 现场编译并缓存）。
引擎目录只读：规则包 rules/rules.json 运行时不改写；用户数据一律写在 --data-dir。
"""
from __future__ import annotations

import difflib
import gzip
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import desktop_edges

OPS_DETECTORS = {"derived_from_throttled"}
SCHEMA_VERSION = "0.3.0"
SKILL_DIR = Path(__file__).resolve().parent.parent
RULES_PATH = SKILL_DIR / "rules" / "rules.json"
APP = "xhs-check"
PLATFORMS = ["xhs", "douyin", "channels", "bilibili", "youtube", "x"]
OCR_SWIFT = Path(__file__).resolve().parent / "vision_ocr.swift"
CST = timezone(timedelta(hours=8))
OK_STATUSES = ("viral", "normal")
BAD_STATUSES = ("throttled",)
LABELED = ("viral", "normal", "low", "throttled")

# ---------- 文本 ----------

def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").lower()


def compact(s: str) -> str:
    return re.sub(r"[\W_]+", "", norm(s))


_TS = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def parse_subtitle(path: str | Path) -> tuple[list[list], float]:
    """返回 ([[start, end, text], ...], 时长秒)。.txt 按 4.2 字/秒估算时间轴。"""
    raw = Path(path).read_text(encoding="utf-8", errors="ignore")
    cues = []
    if _TS.search(raw):
        for blk in re.split(r"\n\s*\n", raw.replace("\r", "")):
            lines = blk.strip().split("\n")
            for i, ln in enumerate(lines):
                m = _TS.search(ln)
                if m:
                    g = list(map(int, m.groups()))
                    st = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                    en = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                    txt = " ".join(x.strip() for x in lines[i + 1:] if x.strip())
                    cues.append([round(st, 2), round(en, 2), txt])
                    break
        dur = max((c[1] for c in cues), default=0.0)
    else:
        txt = re.sub(r"\s+", " ", raw).strip()
        cues = [[round(i / 4.2, 2), round((i + 40) / 4.2, 2), txt[i:i + 40]] for i in range(0, len(txt), 40)]
        dur = len(txt) / 4.2
    return cues, dur


# ---------- OCR ----------

def _platform_dir(kind: str) -> Path:
    """缓存目录（可随时删除）：macOS ~/Library/Caches，Windows %LOCALAPPDATA%，Linux $XDG_CACHE_HOME。"""
    home = Path.home()
    if sys.platform == "darwin":
        root = home / "Library" / ("Caches" if kind == "cache" else "Application Support")
    elif os.name == "nt":
        env = "LOCALAPPDATA" if kind == "cache" else "APPDATA"
        root = Path(os.environ.get(env) or home / "AppData" / ("Local" if kind == "cache" else "Roaming"))
    else:
        env, fallback = ("XDG_CACHE_HOME", ".cache") if kind == "cache" else ("XDG_DATA_HOME", ".local/share")
        root = Path(os.environ.get(env) or home / fallback)
    return root / APP


def default_data_dir() -> Path:
    """个人数据空间：--data-dir > XHS_CHECK_HOME > 旧变量 OIL_PUBLISH_CHECK_HOME > ~/.xhs-check。永不落在引擎目录。"""
    env = os.environ.get("XHS_CHECK_HOME") or os.environ.get("OIL_PUBLISH_CHECK_HOME")
    return Path(env) if env else Path.home() / ".xhs-check"


class DataDir:
    """用户可写数据：profile.json、cases.jsonl、corpus/、calibration/、baseline_samples.jsonl。"""

    def __init__(self, path=None):
        self.root = (Path(path) if path else default_data_dir()).expanduser().resolve()
        if self.root == SKILL_DIR or SKILL_DIR in self.root.parents:
            raise ValueError("数据目录不能放在引擎目录内，请用 --data-dir 指到别处")
        self.profile = self.root / "profile.json"
        self.cases = self.root / "cases.jsonl"
        self.corpus = self.root / "corpus"
        self.calibration = self.root / "calibration"
        self.state = self.calibration / "state.json"
        self.samples = self.root / "baseline_samples.jsonl"


def _cache_dir() -> Path:
    base = Path(os.environ.get("OPC_CACHE_DIR") or _platform_dir("cache"))
    base.mkdir(parents=True, exist_ok=True)
    return base


def ocr_available() -> bool:
    return sys.platform == "darwin"


def ocr_binary() -> Path:
    src = OCR_SWIFT.read_bytes()
    out = _cache_dir() / f"vision_ocr-{hashlib.sha1(src).hexdigest()[:10]}"
    if not out.exists():
        if not shutil.which("swiftc"):
            raise RuntimeError("未找到 swiftc：深检需要 macOS + Xcode Command Line Tools")
        subprocess.run(["swiftc", "-O", str(OCR_SWIFT), "-o", str(out)], check=True,
                       capture_output=True, timeout=300)
    return out


def _run_ocr(items: list[dict], fast: bool = False) -> list[dict]:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(items, f)
        lst = f.name
    try:
        cmd = [str(ocr_binary()), lst] + (["fast"] if fast else [])
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if p.returncode:
            raise RuntimeError(f"Vision OCR 失败：{p.stderr[-400:]}")
    finally:
        os.unlink(lst)
    frames = []
    for line in p.stdout.splitlines():
        if line.startswith("{"):
            o = json.loads(line)
            lines = o.get("lines", [])
            frames.append({"t": float(o["time"]), "error": o.get("error"),
                           "confidence": [round(l["conf"], 4) for l in lines],
                           "lines": [[l["text"], [round(v, 4) for v in l["box"]]] for l in lines]})
    if len(frames) != len(items):
        raise RuntimeError("OCR 返回帧数不一致")
    return frames


def ocr_video(video: str | Path, interval: float = 3.0, width: int = 1080, fast: bool = False,
              meta: dict | None = None, dense_edges=True, all_frames=False) -> list[dict]:
    """按源帧 PTS 选每桶首帧。加密帧仅供定位，不加入常规帧占比。"""
    if not 0 < interval < float("inf"):
        raise ValueError("抽帧间隔必须为有限正数")
    duration = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
         "-of", "default=nw=1:nk=1", str(video)], text=True).strip())
    select = f"isnan(prev_selected_t)+gt(floor(t/{interval}),floor(prev_selected_t/{interval}))"
    if dense_edges:
        select += f"+(lt(t,15)+gte(t,{duration-15}))*gt(floor(t*2),floor(prev_selected_t*2))"
    if all_frames:
        select = "1"
    vf = f"select='{select}',scale='min({width},iw)':-2,showinfo=checksum=0"
    with tempfile.TemporaryDirectory(prefix="opc-frames-") as dest:
        for mode, extra in [("videotoolbox", ["-hwaccel", "videotoolbox"]), ("software", [])]:
            out = Path(dest) / mode
            out.mkdir()
            p = subprocess.run(["ffmpeg", "-nostdin", "-nostats", "-loglevel", "info", *extra,
                                "-i", str(video), "-map", "0:v:0", "-vf", vf, "-fps_mode", "passthrough",
                                "-q:v", "3", str(out / "f%07d.jpg")], capture_output=True, text=True)
            if not p.returncode:
                break
        if p.returncode:
            raise RuntimeError(p.stderr[-600:])
        files = sorted(out.glob("f*.jpg"))
        timebase = re.search(r"config in time_base:\s*(\d+)/(\d+)", p.stderr)
        pts = re.findall(r"\bn:\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:", p.stderr)
        if not timebase or not files or len(pts) != len(files):
            raise RuntimeError(f"源帧时间戳未对齐，PTS {len(pts)} / JPEG {len(files)}")
        stamps = [int(x) * int(timebase[1]) / int(timebase[2]) for x in pts]
        frames = _run_ocr([{"path": str(f), "time": t} for f, t in zip(files, stamps)], fast)
        desktop_edges.annotate(files, frames)
        if all_frames:
            for frame, end in zip(frames, stamps[1:] + [duration]):
                frame.update(regular=True, weight_s=max(0, end - frame["t"]))
            if meta is not None:
                meta.update(sample_mode=mode, timestamp_source="source_pts", duration_s=duration,
                            dense_edges=False, all_frames=True, regular_frames=len(frames))
            return frames
        buckets = set()
        for fr in frames:
            bucket = int((fr["t"] + 1e-8) / interval)
            fr["regular"] = bucket not in buckets
            fr["weight_s"] = min(interval, max(0, duration - bucket * interval)) if fr["regular"] else 0
            buckets.add(bucket)
        if meta is not None:
            meta.update(sample_mode=mode, timestamp_source="source_pts", duration_s=duration,
                        dense_edges=dense_edges, regular_frames=len(buckets))
        return frames


def regular_frames(frames):
    return [f for f in frames or [] if f.get("regular", True) and not f.get("error")]


def ocr_summary(frames):
    scores = [v for f in frames or [] for v in f.get("confidence", [])]
    return {"sampled": len(frames or []), "regular_valid": len(regular_frames(frames)),
            "errors": [{"t": f["t"], "error": f["error"]} for f in frames or [] if f.get("error")],
            "confidence_min": min(scores, default=None),
            "confidence_mean": round(statistics.mean(scores), 4) if scores else None,
            "frames": [{"t": f["t"], "regular": f.get("regular", True),
                        "confidence": f.get("confidence")} for f in frames or []]}


def cover_digest(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ocr_image(path: str | Path) -> list[dict]:
    return _run_ocr([{"path": str(Path(path).resolve()), "time": 0}])


def region_of(box) -> str:
    x, y, w, h = box
    if y >= 0.90:
        return "bottom"
    if y < 0.08:
        return "top"
    if x + w <= 0.33:
        return "left"
    return "main"


def persistent_texts(frames: list[dict], min_ratio: float = 0.3, pattern=None, max_len=999) -> list[dict]:
    """位置与近似短语共同分桶，一帧每桶一票。只累计实际匹配的采样时长。"""
    frames = regular_frames(frames)
    gaps = [b["t"] - a["t"] for a, b in zip(frames, frames[1:]) if b["t"] > a["t"]]
    step = statistics.median(gaps) if gaps else 0
    buckets = {}
    for i, fr in enumerate(frames):
        for text, box in fr["lines"]:
            if len(text) > max_len or (pattern and not pattern.search(norm(text))):
                continue
            key = (round(box[0] / 0.03), round(box[1] / 0.015), region_of(box))
            label = compact(text)
            if not label:
                continue
            # 位置恰好落在桶边界时，搜索相邻桶；仍须同时满足文字相似和几何邻近。
            matches = []
            for dx in range(-2, 3):
                for dy in range(-1, 2):
                    neighbor = (key[0]+dx, key[1]+dy, key[2])
                    for exemplar, candidate in buckets.get(neighbor, {}).items():
                        x, y, w, h = candidate["box"]
                        if (abs(x-box[0]) > max(.03, .4 * min(w, box[2]))
                                or abs(y-box[1]) > max(.015, min(h, box[3]))):
                            continue
                        similarity = 1 if exemplar == label else difflib.SequenceMatcher(None, exemplar, label).ratio()
                        if similarity >= .8:
                            matches.append((similarity, candidate))
            if matches:
                group = max(matches, key=lambda pair: pair[0])[1]
            else:
                group = {"box": box, "texts": {}, "frames": {}}
                buckets.setdefault(key, {})[label] = group
            if i not in group["frames"]:
                group["frames"][i] = fr
                group["texts"][text] = group["texts"].get(text, 0) + 1
    out = []
    for groups in buckets.values():
        for b in groups.values():
            seen = list(b["frames"].values())
            ratio = len(seen) / len(frames)
            if ratio >= min_ratio:
                out.append({"ratio": round(ratio, 4), "frames": len(seen), "total": len(frames),
                            "estimated_s": round(sum(f.get("weight_s", step) for f in seen), 2),
                            "region": region_of(b["box"]), "box": b["box"],
                            "texts": sorted(b["texts"], key=b["texts"].get, reverse=True)[:5],
                            "t0": seen[0]["t"], "t1": seen[-1]["t"]})
    return sorted(out, key=lambda h: -h["ratio"])


# ---------- 文档 ----------

class Doc:
    """一条待检内容或历史案例的全部可检信号。"""

    def __init__(self, title="", desc="", tags="", cues=None, duration=0.0, ocr=None, cover=None,
                 platform="xhs", published_at=None, account="default", commercial_mode="organic", cover_sha256=None):
        self.title, self.desc, self.tags = title or "", desc or "", tags or ""
        self.cues = cues or []
        self.duration = duration or (self.cues[-1][1] if self.cues else 0.0)
        self.ocr = ocr  # None 表示未做 OCR
        self.cover_sha256 = cover_sha256
        self.cover = cover  # None 表示未做封面 OCR
        self.platform = platform
        self.account = account
        self.commercial_mode = commercial_mode or "organic"  # organic / pugongying / unreported，由发布者声明
        self.published_at = published_at
        self.motion = None  # 画面动态测量，只记录
        self._persist = None

    @property
    def minutes(self) -> float:
        return max(self.duration / 60, 0.5)

    def sub_text(self, t0=None, t1=None) -> str:
        return " ".join(c[2] for c in self.cues
                        if (t0 is None or c[0] >= t0) and (t1 is None or c[0] < t1))

    def persistent(self):
        if self._persist is None:
            self._persist = persistent_texts(self.ocr or [])
        return self._persist

    def to_corpus(self) -> dict:
        return {"title": self.title, "desc": self.desc, "tags": self.tags, "duration": self.duration,
                "cues": self.cues, "ocr": self.ocr, "cover": self.cover}

    @classmethod
    def from_corpus(cls, d: dict, **kw):
        cues = d.get("cues") or []
        cues3 = [c if len(c) == 3 else [c[0], (cues[i + 1][0] if i + 1 < len(cues) else c[0] + 2), c[1]] for i, c in enumerate(cues)]
        return cls(d.get("title", ""), d.get("desc", ""), d.get("tags", ""), cues3, d.get("duration", 0),
                   d.get("ocr"), d.get("cover"), **kw)


# ---------- 规则引擎 ----------

def _rx(patterns) -> re.Pattern:
    if isinstance(patterns, str):
        patterns = [patterns]
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.I)


def _text_scopes(doc: Doc, scopes, window=None) -> list[tuple[str, float | None, str]]:
    """返回 [(scope, 时间码, 文本)]。"""
    out = []
    t0, t1 = (window or [None, None])
    for s in scopes:
        if s == "title":
            out.append(("title", None, norm(doc.title)))
        elif s == "desc":
            # 旧规则将标签合入正文，显式声明 tags 时单独定位。
            text = doc.desc if "tags" in scopes else doc.desc + " " + doc.tags
            out.append(("desc", None, norm(text)))
        elif s == "tags":
            out.append(("tags", None, norm(doc.tags)))
        elif s == "subtitle":
            out += [("subtitle", c[0], norm(c[2])) for c in doc.cues
                    if (t0 is None or c[0] >= t0) and (t1 is None or c[0] < t1)]
        elif s == "cover" and doc.cover:
            out.append(("cover", None, norm(" ".join(l[0] for fr in doc.cover for l in fr["lines"]))))
    return out


def _fmt_t(t):
    return None if t is None else f"{int(t // 60):02d}:{int(t % 60):02d}"


def _ocr_hits(doc: Doc, rx: re.Pattern, regions=None, window=None, join_lines=False):
    frames = []
    t0, t1 = (window or [None, None])
    for fr in regular_frames(doc.ocr):
        if (t0 is not None and fr["t"] < t0) or (t1 is not None and fr["t"] >= t1):
            continue
        texts = [l[0] for l in fr["lines"] if not regions or region_of(l[1]) in regions]
        m = [t for t in texts if rx.search(norm(t))]
        if not m and not regions and join_lines:
            m = [t for t, boxes in adjacent_lines(fr) if len(boxes) > 1 and rx.search(norm(t))]
        if m:
            frames.append((fr["t"], m[0][:60]))
    return frames


def _span(ts):
    return f"{_fmt_t(min(ts))}–{_fmt_t(max(ts))}" if ts else None


def eval_regex(rule, doc: Doc, ctx) -> dict | None:
    rx = _rx(rule["patterns"])
    if rule.get("exclude"):
        ex = _rx(rule["exclude"])
    else:
        ex = None
    th = rule.get("thresholds", {})
    window = th.get("window_s")
    hits, samples, metrics = 0, [], {}
    for scope, t, text in _text_scopes(doc, [s for s in rule["scope"] if s != "ocr"], window):
        for m in rx.finditer(text):
            if ex and ex.search(text):
                continue
            hits += 1
            if len(samples) < 6:
                samples.append({"scope": scope, "t": _fmt_t(t), "time_s": t, "text": text[max(0, m.start() - 12):m.end() + 12]})
    text_ok = hits >= th.get("min_hits", 1)
    if "subtitle" in rule["scope"] and th.get("min_per_min"):
        dens = sum(len(rx.findall(norm(c[2]))) for c in doc.cues) / doc.minutes
        metrics["per_min"] = round(dens, 2)
        text_ok = text_ok and dens >= th["min_per_min"]
    ocr_ok = False
    if "ocr" in rule["scope"] and doc.ocr:
        fr = _ocr_hits(doc, rx, th.get("regions"), window, th.get("join_lines", False))
        if ex:
            fr = [x for x in fr if not ex.search(norm(x[1]))]
        ratio = len(fr) / max(len(regular_frames(doc.ocr)), 1)
        metrics.update(ocr_regular_total=len(regular_frames(doc.ocr)), ocr_frames=len(fr), ocr_frame_ratio=round(ratio, 3), ocr_span=_span([x[0] for x in fr]))
        ocr_ok = len(fr) >= th.get("min_frames", 1) and ratio >= th.get("min_frame_ratio", 0)
        metrics["match_times_s"] = [t for t, _ in fr]
        for t, txt in fr[:: max(1, len(fr) // 4)][:4]:
            samples.append({"scope": "ocr", "t": _fmt_t(t), "time_s": t, "text": txt})
    if not (text_ok and hits) and not ocr_ok:
        return None
    metrics["text_hits"] = hits
    return {"metrics": metrics, "samples": samples}


_NEGATIVE = re.compile(r"不要|禁止|严禁|不应|不能|不允许|不建议|别再|切勿|请勿|并非|避免|谨防|拒绝|不是|无需|不做|不支持|不需要|不能够|不可以|不鼓励|不准|别去|不搞")


# 「别加我微信」类祈使否定；排除「特别、区别、级别」等构词。
_DONT = re.compile(r"(?<![特区级类个分辨识告差性派鉴])别(?:再|去|来|随便|轻易)?$")


def affirmative(text, start):
    clause = re.split(r"[。！？!?；;，,\n]|但是|不过|而是|然后", text[:start])[-1]
    return (not _NEGATIVE.search(clause[-32:]) and not clause.endswith("不")
            and not _DONT.search(clause[-6:]))


def adjacent_lines(fr):
    """只合并同一画面中空间相邻、阅读顺序一致的两行。"""
    lines = fr.get("lines", [])
    for i, (text, box) in enumerate(lines):
        yield text, [box]
        x, y, w, h = box
        for other, b in lines[i + 1:i + 4]:
            bx, by, bw, bh = b
            if ((abs(y-by) < max(h, bh)*.65 and -.02 <= bx-x-w <= .12)
                    or (0 < by-y < max(.045, 2.5*h) and abs(x-bx) < .12)):
                yield text + other, [box, b]


def eval_trade(rule, doc, ctx):
    rx = _rx(rule["patterns"])
    samples = []
    counts = set()

    def scan(scope, parts, t=None, boxes=None, times=None):
        texts = [re.sub(r"\s+", "", norm(p)) for p in parts]
        full = "".join(texts)
        for m in rx.finditer(full):
            if not affirmative(full, m.start()) or _NEGATIVE.search(m.group()):
                continue
            if len(parts) > 1 and not m.start() < len(texts[0]) < m.end():
                continue
            key = (scope, t, m.group())
            if key in counts:
                continue
            counts.add(key)
            if len(samples) < 8:
                snippet = " / ".join(parts)
                if len(snippet) > 240:
                    snippet = full[max(0,m.start()-50):m.end()+50]
                samples.append({"scope": scope, "t": _fmt_t(t), "text": snippet,
                                "time_s": t, "cue_ranges": times, "boxes": boxes, "match": m.group()})

    for scope, t, text in _text_scopes(doc, ["title", "desc"]):
        scan(scope, [text])
    for i, (t, end, text) in enumerate(doc.cues):
        prev = doc.cues[i-1] if i else None
        nearby = prev and 0 <= t-prev[0] <= 8 and t-prev[1] <= 2 and len(prev[2]) <= 48
        if not (nearby and re.search(r"(不要|禁止|严禁|切勿|请勿|避免)[：:\s]*$", prev[2])):
            scan("subtitle", [text], t, times=[[t, end]])
        if nearby and len(text) <= 48:
            scan("subtitle", [prev[2], text], prev[0], times=[prev[:2], [t, end]])
    for scope, frames in (("ocr", doc.ocr), ("cover", doc.cover)):
        for fr in frames or []:
            if fr.get("error"):
                continue
            for text, boxes in adjacent_lines(fr):
                scan(scope, [text], fr["t"], boxes=boxes)
    if counts:
        return {"samples": samples, "metrics": {"distinct_hits": len(counts)}}


def eval_concept_groups(rule, doc: Doc, ctx) -> dict | None:
    th = rule["thresholds"]
    window = th.get("window_s", 90)
    patterns = [(name, _rx(pats)) for name, pats in rule["groups"].items()]
    events = []
    for scope, t, text in _text_scopes(doc, rule["scope"]):
        for name, rx in patterns:
            m = next((m for m in rx.finditer(text) if affirmative(text, m.start())), None)
            if m:
                events.append((t, name, scope, text[max(0, m.start()-16):m.end()+16]))
    if "ocr" in rule["scope"]:
        for fr in regular_frames(doc.ocr):
            for name, rx in patterns:
                for raw, box in fr["lines"]:
                    text = norm(raw)
                    if any(affirmative(text, m.start()) for m in rx.finditer(text)):
                        events.append((fr["t"], name, "ocr", text[:80]))
                        break
    best = []
    # 标题和简介只能在自身语境内成组，不把全局文字复制进每个窗口。
    for start in sorted({e[0] for e in events}, key=lambda t: -1 if t is None else t):
        found, times = {}, {}
        for t, name, scope, text in events:
            if start is None and t is not None or start is not None and (t is None or not start <= t <= start + window):
                continue
            if scope == "ocr":
                times.setdefault(name, set()).add(t)
                if len(times[name]) < th.get("min_ocr_frames_per_group", 1):
                    continue
            found.setdefault(name, {"scope": scope, "t": _fmt_t(t), "time_s": t, "group": name, "text": text})
        if len(found) > len(best):
            best = list(found.values())
    if len(best) >= th.get("min_groups", 2):
        return {"metrics": {"groups_hit": [s["group"] for s in best], "n_groups": len(best),
                            "window_s": window}, "samples": best}


def eval_family_density(rule, doc: Doc, ctx) -> dict | None:
    if not doc.cues:
        return None
    fam = ctx["families"][rule["family"]]
    rx = _rx(fam)
    dens = sum(len(rx.findall(norm(c[2]))) for c in doc.cues) / doc.minutes
    th = rule.get("thresholds", {})
    base = ctx.get("baseline", {}).get(rule["family"], {})
    limit = th.get("min_per_min") or base.get(th.get("baseline_key", "ok_p90"))
    if limit is None or dens < limit:
        return None
    samples = [{"scope": "subtitle", "time_s": t, "t": _fmt_t(t), "text": txt} for t, end, txt in doc.cues
               if rx.search(norm(txt))]
    return {"metrics": {"per_min": round(dens, 2), "threshold": round(limit, 2),
                        "ok_median": base.get("ok_median"), "ok_p90": base.get("ok_p90"),
                        "throttled_median": base.get("throttled_median")}, "samples": samples[:6]}


def eval_opening(rule, doc: Doc, ctx) -> dict | None:
    th = rule["thresholds"]
    w = th.get("window_s", 30)
    ops = _rx(ctx["families"][rule["family"]])
    dev = _rx(ctx["families"][rule["counter_family"]])
    text = norm(doc.sub_text(0, w))
    if "ocr" in rule["scope"] and doc.ocr:
        unique = dict.fromkeys(compact(line) for fr in regular_frames(doc.ocr) if fr["t"] < w
                               for line, box in fr["lines"] if region_of(box) == "main")
        spoken = compact(text)
        text += " " + " ".join(line for line in unique if line not in spoken)
    if "title" in rule["scope"]:
        text += " " + norm(doc.title)
    n_ops, n_dev = len(ops.findall(text)), len(dev.findall(text))
    milestone = bool(_rx(th["milestone"]).search(text)) if th.get("milestone") else True
    if n_ops >= th.get("min_ops", 3) and n_dev <= th.get("max_dev", 1) and milestone:
        return {"metrics": {"ops_hits": n_ops, "dev_hits": n_dev, "window_s": w},
                "samples": [{"scope": "subtitle", "t": "00:00", "time_s": 0, "text": doc.sub_text(0, w)[:120]}]}
    return None


def eval_persistent(rule, doc: Doc, ctx) -> dict | None:
    if not doc.ocr:
        return None
    rx = _rx(rule["patterns"])
    th = rule.get("thresholds", {})
    regions, max_len = th.get("regions"), th.get("max_len", 999)
    hits = [p for p in persistent_texts(doc.ocr, th.get("min_ratio", .3), rx, max_len)
            if p["frames"] >= th.get("min_frames", 1) and (not regions or p["region"] in regions)]
    if not hits:
        return None
    return {"metrics": {"persistent_items": len(hits), "items": hits, "max_ratio": max(h["ratio"] for h in hits),
                        "regions": sorted({h["region"] for h in hits})},
            "samples": [{"scope": "ocr", "time_s": h["t0"], "t": f"{_fmt_t(h['t0'])}–{_fmt_t(h['t1'])}",
                         "text": f"[{h['region']} {h['frames']}/{h['total']} 帧，约 {h['estimated_s']}s] {h['texts'][0]}"} for h in hits[:5]]}


# ---------- 同源指纹（操作层） ----------

def shingles(text: str, k: int = 4) -> set:
    s = compact(text)
    return {s[i:i + k] for i in range(max(len(s) - k + 1, 0))}


def similarity(a_text: str, b_text: str) -> dict:
    """a 为新版，b 为母片。containment=child_in_parent 只说明新版是不是母片子集；
    parent_coverage 说明母片被新版原样保留了多少，两者方向相反，不能互相代替。"""
    a, b = shingles(a_text), shingles(b_text)
    if not a or not b:
        return {"jaccard": 0.0, "containment": 0.0, "child_in_parent": 0.0, "parent_coverage": 0.0}
    inter = len(a & b)
    cip = round(inter / len(a), 3)
    return {"jaccard": round(inter / len(a | b), 3), "containment": cip, "child_in_parent": cip,
            "parent_coverage": round(inter / len(b), 3)}


def opening_same(child: "Doc", parent: "Doc", gap: int = 6, window: int = 4000) -> dict:
    """新版与母片从开头起连续一致的字幕秒数。允许每处不超过 gap 字的识别差异，开头错位超过 gap 记 0。"""
    chars, stamps = [], []
    for st, en, tx in child.cues:
        t = compact(tx)
        for k, ch in enumerate(t):
            chars.append(ch)
            stamps.append(st + (en - st) * (k + 1) / len(t))
    a = "".join(chars)[:window]
    b = "".join(compact(c[2]) for c in parent.cues)[:window + 2000]
    ia = ib = 0
    if a and b:
        for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
            if not blk.size or blk.a - ia > gap or blk.b - ib > gap or (not ia and blk.size < 3):
                break
            ia, ib = blk.a + blk.size, blk.b + blk.size
    return {"opening_same_s": round(stamps[ia - 1], 2) if ia else 0.0, "opening_same_chars": ia}


def source_overlap(child: "Doc", parent: "Doc", parent_id: str | None = None) -> dict:
    """双向同源度量，只记录，不设阈值。"""
    sim = similarity(child.sub_text(), parent.sub_text())
    out = {"parent_id": parent_id, "child_in_parent": sim["child_in_parent"],
           "parent_coverage": sim["parent_coverage"], "jaccard": sim["jaccard"]}
    out.update(opening_same(child, parent) if child.cues and parent.cues else {"opening_same_s": None, "opening_same_chars": None})
    return out


def _overlap_text(child: "Doc", parent: "Doc") -> tuple[dict, str]:
    o = source_overlap(child, parent)
    return o, (f"新版含于母片 {o['child_in_parent']} / 母片保留率 {o['parent_coverage']} / "
               f"开头同 {o['opening_same_s']}s / Jaccard {o['jaccard']}")


# ---------- 画面动态（只记录） ----------

MOTION_FPS = 2
MOTION_STATIC_DIFF = 1.0   # 64 宽灰度平均帧差（0–255）低于此值记为低动态，仅为测量口径
MOTION_CHANGE_DIFF = 6.0   # 前 5 秒任一帧差达到此值记为有明显画面变化，仅为测量口径


def motion_from_series(stamps: list[float], diffs: list[float], head: list[float] | None = None) -> dict:
    """stamps[i]/diffs[i]：第 i 与 i+1 帧的间隔秒数和平均绝对差（0–255）。按时长加权。纯测量，不产出告警。"""
    head = head if head is not None else diffs[:10]
    if not diffs:
        return {"static_ratio": None, "first5s_motion": None, "first5s_max_diff": None,
                "first5s_has_motion": None, "max_static_span_s": None}
    total = sum(stamps) or 1
    run = best = 0.0
    for gap, d in zip(stamps, diffs):
        run = run + gap if d < MOTION_STATIC_DIFF else 0.0
        best = max(best, run)
    out = {"static_ratio": round(sum(g for g, d in zip(stamps, diffs) if d < MOTION_STATIC_DIFF) / total, 3),
           "max_static_span_s": round(best, 1)}
    out.update(first5s_motion=round(sum(head) / len(head), 2) if head else None,
               first5s_max_diff=round(max(head), 2) if head else None,
               first5s_has_motion=(max(head) >= MOTION_CHANGE_DIFF) if head else None)
    return out


def _gray_frames(video, args, size, showinfo=False, pre=""):
    vf = pre + f"scale={size}:{size}:flags=area,format=gray" + (",showinfo" if showinfo else "")
    err = ""
    for extra in (["-hwaccel", "videotoolbox"], []):
        p = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "info" if showinfo else "error", *extra, *args[0],
                            "-i", str(video), *args[1], "-map", "0:v:0", "-an", "-vf", vf,
                            "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True)
        err = p.stderr.decode(errors="ignore")
        if not p.returncode and p.stdout:
            n = size * size
            frames = [p.stdout[i:i + n] for i in range(0, len(p.stdout) - n + 1, n)]
            pts = [float(x) for x in re.findall(r"pts_time:\s*(-?[\d.]+)", err)] if showinfo else []
            return frames, pts
    raise RuntimeError("画面动态计算失败：" + err[-300:])


def _diff(a: bytes, b: bytes) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def visual_motion(video: str | Path, size: int = 48) -> dict:
    """ffmpeg 低分辨率灰度帧差，几秒内完成。只记录，不触发 WARN/BLOCK。

    前 5 秒逐帧按 2 fps 全解码；全片只解关键帧（-skip_frame nokey），按真实 PTS 间隔加权。
    关键帧过稀（中位间隔 > 4s）时如实给出 keyframe_gap_s，静止跨度精度随之下降。
    """
    t0 = time.perf_counter()
    head_frames, _ = _gray_frames(video, ([], ["-t", "5.5"]), size, pre=f"fps={MOTION_FPS},")
    head_diffs = [_diff(a, b) for a, b in zip(head_frames, head_frames[1:])]
    keys, pts = _gray_frames(video, (["-skip_frame", "nokey"], []), size, showinfo=True)
    if len(pts) != len(keys):
        pts = [i * 2.0 for i in range(len(keys))]
    gaps = [max(b - a, 0) for a, b in zip(pts, pts[1:])]
    diffs = [_diff(a, b) for a, b in zip(keys, keys[1:])]
    out = motion_from_series(gaps, diffs, head_diffs)
    out.update(keyframes=len(keys), keyframe_gap_s=round(statistics.median(gaps), 2) if gaps else None,
               head_fps=MOTION_FPS, static_diff_threshold=MOTION_STATIC_DIFF, change_diff_threshold=MOTION_CHANGE_DIFF,
               elapsed_s=round(time.perf_counter() - t0, 2), note="只记录，不参与 PASS/WARN/BLOCK")
    return out


def title_ratio(a: str, b: str) -> float:
    return round(difflib.SequenceMatcher(None, compact(a), compact(b)).ratio(), 3)


def parse_time(s: str | None) -> datetime | None:
    if not isinstance(s, str) or not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace(" ", "T").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=CST)


def verified(case):
    return (case.get("review_axis") or {}).get("receipt_verified", case.get("receipt_verified")) is True


def outcome(case):
    """显式分发观察优先。旧正常/爆款仅作代理对照，低播与审核码不定义分发。"""
    axis = case.get("distribution_axis") or {}
    status = axis.get("status")
    if status == "normal":
        return "ok"
    if status in ("followers_only", "low_exposure") or axis.get("creator_observed_throttled") is True:
        return "bad"
    if case.get("legacy_proxy", not axis):
        if case.get("status") in BAD_STATUSES:
            return "bad"
        if case.get("status") in OK_STATUSES:
            return "ok"
    return None


def topic(case):
    return case.get("topic") or case.get("topic_key") or case["id"]


def independent(cases, platform="xhs", *, sensitivity=False):
    """先冻结每题首个可核版本，再判断通道覆盖，不用派生版代填。"""
    first, pairs = {}, []
    dated = [(parse_time(c.get("published_at")), c) for c in cases
             if c.get("platform") == platform and c.get("status") != "unpublished"
             and (verified(c) or sensitivity) and outcome(c)]
    for pt, c in sorted(dated, key=lambda pair: (pair[0] or datetime.max.replace(tzinfo=CST), pair[1]["id"])):
        if not pt and not sensitivity:
            continue
        key = topic(c)
        if key in first or c.get("derived_from"):
            pairs.append((first.get(key), c))
        else:
            first[key] = c
    return list(first.values()), pairs


def history_before(cases, doc, *, require_result=False, include_declared=False):
    now = parse_time(doc.published_at) if doc.published_at else datetime.now(CST)
    if now is None:
        raise ValueError("无效发布时间")
    for c in cases:
        pt = parse_time(c.get("published_at"))
        if (not pt or pt >= now or c.get("platform") != doc.platform
                or c.get("account", "default") != doc.account or c.get("status") == "unpublished"):
            continue
        # 覆盖统计可计入作者登记的发布。规则与校准仍沿用原证据要求。
        if (not include_declared and ("review_axis" in c or "receipt_verified" in c)
                and not verified(c) and not c.get("documented_publication")):
            continue
        if require_result:
            known = c.get("outcome_at") or c.get("recorded_at")
            if known and not (parse_time(known) and parse_time(known) < now):
                continue
            if not known and doc.published_at:
                continue
        yield c


def eval_ops(rule, doc: Doc, ctx) -> dict | None:
    text = doc.sub_text()
    if not text:
        return None
    th = rule.get("thresholds", {})
    history = history_before(ctx.get("cases", []), doc, require_result=True)
    cases = sorted(history, key=lambda c: parse_time(c["published_at"]), reverse=True)
    samples = []
    for c in cases:
        if outcome(c) != "bad":
            continue
        sim = similarity(text, ctx["case_text"](c))
        if sim["containment"] >= th.get("containment", 0.6):
            detail = f"包含度 {sim['containment']}（Jaccard {sim['jaccard']}）"
            if ctx.get("case_doc"):
                _, detail = _overlap_text(doc, ctx["case_doc"](c))
            samples.append({"scope": "ops", "t": None, "text": f"与有分发异常线索的 {c['id']}《{c.get('title','')}》{detail}"})
    if samples:
        return {"metrics": {"matches": len(samples)}, "samples": samples[:5]}
    return None


COMMERCIAL_MODES = ["organic", "pugongying", "unreported"]


def eval_commercial_mode(rule, doc: Doc, ctx) -> dict | None:
    """只看发布者声明的合作方式，不从文本猜测商单。"""
    modes = rule.get("thresholds", {}).get("modes", [])
    if doc.commercial_mode not in modes:
        return None
    return {"metrics": {"commercial_mode": doc.commercial_mode},
            "samples": [{"scope": "inputs", "t": None, "time_s": None,
                         "text": f"--commercial-mode {doc.commercial_mode}：小红书商业推广须通过蒲公英报备，"
                                 "未报备私单（水下商单）属于平台明文高危红线，极易触发限流或违规"}]}


# 「没有优惠码」「不用扫码」这类否定在 affirmative 之外再补一层。
_COMBO_NEG = re.compile(r"(?:没有|没|无|不用|不含|不带|不会|并没有|免去)$")


def _combo_hits(rx: re.Pattern, doc: Doc, scopes) -> list[tuple[str, float | None, str]]:
    hits = []
    text_scopes = [s for s in scopes if s not in ("ocr", "subtitle")]
    for scope, t, text in _text_scopes(doc, text_scopes):
        flat = re.sub(r"\s+", "", text)
        for m in rx.finditer(flat):
            clause = re.split(r"[。！？!?；;，,]", flat[:m.start()])[-1]
            if not affirmative(flat, m.start()) or _COMBO_NEG.search(clause[-4:]):
                continue
            hits.append((scope, t, flat[max(0, m.start() - 12):m.end() + 12]))
            break
    if "subtitle" in scopes and doc.cues:
        seen_sub = set()

        def scan_sub(parts, t):
            texts = [re.sub(r"\s+", "", norm(p)) for p in parts]
            flat = "".join(texts)
            for m in rx.finditer(flat):
                clause = re.split(r"[。！？!?；;，,]", flat[:m.start()])[-1]
                if not affirmative(flat, m.start()) or _COMBO_NEG.search(clause[-4:]):
                    continue
                if len(parts) > 1 and not m.start() < len(texts[0]) < m.end():
                    continue
                key = (t, m.group())
                if key not in seen_sub:
                    seen_sub.add(key)
                    hits.append(("subtitle", t, flat[max(0, m.start() - 12):m.end() + 12]))
                break

        for i, (t, end, text) in enumerate(doc.cues):
            prev = doc.cues[i - 1] if i else None
            nearby = prev and 0 <= t - prev[0] <= 8 and t - prev[1] <= 2 and len(prev[2]) <= 48
            if not (nearby and re.search(r"(不要|禁止|严禁|切勿|请勿|避免)[：:\s]*$", prev[2])):
                scan_sub([text], t)
            if nearby and len(text) <= 48:
                scan_sub([prev[2], text], prev[0])
    if "ocr" in scopes and doc.ocr:
        seen_ocr = set()
        for fr in doc.ocr:
            if fr.get("error"):
                continue
            for raw, _boxes in adjacent_lines(fr):
                flat = re.sub(r"\s+", "", norm(raw))
                for m in rx.finditer(flat):
                    clause = re.split(r"[。！？!?；;，,]", flat[:m.start()])[-1]
                    if not affirmative(flat, m.start()) or _COMBO_NEG.search(clause[-4:]):
                        continue
                    key = (fr["t"], m.group())
                    if key not in seen_ocr:
                        seen_ocr.add(key)
                        hits.append(("ocr", fr["t"], flat[max(0, m.start() - 12):m.end() + 12]))
                    break
    return hits


def eval_signal_combo(rule, doc: Doc, ctx) -> dict | None:
    """两类信号必须同时成立：任一类单独出现都不告警。字幕与画面 OCR 之间要求落在 window_s 内。"""
    th = rule.get("thresholds", {})
    groups = rule["signal_groups"]
    scopes = rule["scope"]
    found = {name: _combo_hits(_rx(pats), doc, scopes) for name, pats in groups.items()}
    if not all(found.values()):
        return None
    window = th.get("window_s")
    a_name, b_name = list(groups)[:2]
    pairs = [(x, y) for x in found[a_name] for y in found[b_name]
             if window is None or x[1] is None or y[1] is None or abs(x[1] - y[1]) <= window]
    if not pairs:
        return None
    samples = []
    for a, b in pairs:
        for x in (a, b):
            item = {"scope": x[0], "t": _fmt_t(x[1]), "time_s": x[1], "text": x[2]}
            if item not in samples and len(samples) < 6:
                samples.append(item)
        if len(samples) >= 6:
            break
    return {"metrics": {"pairs": len(pairs), **{f"{k}_hits": len(v) for k, v in found.items()}}, "samples": samples}


def eval_screen_product(rule, doc: Doc, ctx) -> dict | None:
    """只组合单帧证据。不同页面的地址、价格、按钮不可相互补足。"""
    rx = {name: _rx(patterns) for name, patterns in rule["signal_groups"].items()}
    samples = []
    segments = []
    previous = None
    for frame in sorted(doc.ocr or [], key=lambda f: f["t"]):
        if frame.get("error"):
            previous = None
            continue
        lines = [norm(text).strip() for text, _ in frame["lines"]]
        address = next((m.group() for line in lines for m in rx["domain"].finditer(line)), None)
        if not address or rx["non_product"].search(address):
            previous = None
            continue
        # 只认短按钮或明确购买文案，排除文章段落、解释或否定句。
        hits = {}
        for line in lines:
            if len(line) > 100 or _NEGATIVE.search(line):
                continue
            for name, pattern in rx.items():
                if name in ("domain", "non_product") or name in hits:
                    continue
                if pattern.search(line):
                    hits[name] = line
        evidence = None
        if "offer" in hits and "workspace" not in hits:
            evidence = hits["offer"]
        elif "bundle" in hits and address.split("/")[0] in hits["bundle"]:
            evidence = hits["bundle"]
        elif "price" in hits and ("pricing" in hits or "download" in hits):
            evidence = hits["price"] + " · " + (hits.get("pricing") or hits["download"])
        elif "trial" in hits and "download" in hits:
            evidence = hits["trial"] + " · " + hits["download"]
        elif "member" in hits and "badge" in hits:
            evidence = hits["member"] + " · " + hits["badge"]
        if not evidence:
            previous = None
            continue
        t = frame["t"]
        if not segments or previous != address or t - segments[-1][-1] > rule["thresholds"]["max_gap_s"]:
            segments.append([t, t])
            samples.append({"scope": "ocr", "t": _fmt_t(t), "time_s": t,
                            "text": address.split("/")[0] + " · " + evidence})
        else:
            segments[-1][-1] = t
        previous = address
        samples[-1]["t"] = _span(segments[-1]) if segments[-1][0] != t else _fmt_t(t)
    if samples:
        return {"metrics": {"ocr_segments_s": segments}, "samples": samples}


def eval_desktop_edges(rule, doc, ctx):
    samples, metrics = [], {}
    for side, times, total in desktop_edges.persistent_edges(doc.ocr, rule["thresholds"]):
        label = "左侧" if side == "left" else "底部"
        metrics[side] = {"times_s": times, "total": total}
        samples.append({"scope": "ocr", "t": _span(times), "time_s": times[0],
                        "text": f"{label}疑似常驻图标，{len(times)}/{total} 个采样点。首末之间可能有间断，请人工确认 App。"})
    if samples:
        return {"metrics": metrics, "samples": samples}


def _screen_time(t):
    seconds, ms = divmod(round(t * 1000), 1000)
    return _fmt_t(seconds) + (f".{ms:03d}" if ms else "")


def eval_file_source(rule, doc, ctx):
    groups = {key: _rx(patterns) for key, patterns in rule["signal_groups"].items()}
    segments, samples = [], []
    previous = None
    for frame in sorted(doc.ocr, key=lambda f: f["t"]):
        if frame.get("error"):
            previous = None
            continue
        labels = [(compact(text), box) for text, box in frame["lines"]]
        file_ui = any(groups["ui"].fullmatch(text) for text, _ in labels)
        hits = set()
        for text, box in labels:
            if groups["source"].fullmatch(text):
                hits.add(text)
            elif groups["app"].fullmatch(text) and box:
                x, y, w, h = box
                # 底部居中的普通字幕容易被当成图标提示。
                edge = x < .08 or (y >= .92 and abs(x + w / 2 - .5) > .15)
                if w <= .18 and h <= .06 and (file_ui or edge):
                    hits.add(text)
        if not hits:
            previous = None
            continue
        t = frame["t"]
        if previous != hits or t - segments[-1][1] > rule["thresholds"]["max_gap_s"]:
            segments.append([t, t])
            samples.append({"scope": "ocr", "time_s": t, "text": "、".join(sorted(hits))})
        segments[-1][1] = t
        start = segments[-1][0]
        samples[-1]["t"] = _screen_time(start) if start == t else f"{_screen_time(start)}–{_screen_time(t)}"
        previous = hits
    if samples:
        return {"metrics": {"ocr_segments_s": segments}, "samples": samples}


DETECTORS = {"desktop_edges": eval_desktop_edges, "file_source": eval_file_source,
             "screen_product": eval_screen_product, "trade": eval_trade, "commercial_mode": eval_commercial_mode, "signal_combo": eval_signal_combo, "regex": eval_regex, "concept_groups": eval_concept_groups, "family_density": eval_family_density,
             "opening": eval_opening, "persistent_text": eval_persistent,
             **dict.fromkeys(OPS_DETECTORS, eval_ops)}

NEEDS = {"edges": lambda d: sum("edge_candidates" in f for f in d.ocr or []) >= 3,
         "ocr": lambda d: bool(regular_frames(d.ocr)), "cover": lambda d: bool(regular_frames(d.cover)),
         "subtitle": lambda d: bool(d.cues)}


def rule_applicable(rule, doc: Doc) -> bool:
    plats = rule.get("platforms", ["all"])
    if "all" not in plats and doc.platform not in plats and doc.platform != "all":
        return False
    if doc.platform in (rule.get("exclude_platforms") or []):
        return False
    if doc.commercial_mode in rule.get("thresholds", {}).get("skip_modes", []):
        return False
    need = rule.get("requires")
    if need == "ocr" and "cover" in rule["scope"] and NEEDS["cover"](doc):
        return True
    return not need or NEEDS[need](doc)


def layer_for(rule, platform) -> str:
    return (rule.get("layer_by_platform") or {}).get(platform, rule["layer"])


def evaluate(rules: dict, doc: Doc, ctx: dict, include_ops: bool = True) -> list[dict]:
    ctx = dict(ctx)
    ctx.setdefault("families", rules["families"])
    ctx.setdefault("baseline", rules.get("baseline", {}))
    out = []
    for r in rules["rules"]:
        if r.get("disabled") or not rule_applicable(r, doc):
            continue
        if r["detector"] in OPS_DETECTORS and not include_ops:
            continue
        res = DETECTORS[r["detector"]](r, doc, ctx)
        if res:
            verified = r.get("verified_platforms") or []
            cap = 85 if r.get("provenance") in ("platform_text", "platform_policy") and doc.platform in verified else 50
            if r["id"] in (ctx.get("calibrated_rules") or ()):
                cap = max(cap, 70)
            elif r.get("confidence_cap_pct"):  # 规则自带上限，只约束未经用户校准的情况
                cap = min(cap, r["confidence_cap_pct"])
            out.append({"rule_id": r["id"], "detector": r["detector"], "legacy_ids": r.get("legacy_ids", []), "layer": layer_for(r, doc.platform),
                        "evidence_level": r["evidence_level"], "provenance": r.get("provenance", "author_observation"),
                        "confidence_cap_pct": cap,
                        "scope": r["scope"], "title": r["title"], "action_hint": r.get("action_hint", ""),
                        "rationale": r.get("rationale", ""), "counterexamples": r.get("counterexamples", []),
                        "provisional": bool(r.get("provisional")), "source": r.get("source"),
                        "trade_signal": bool(r.get("trade_signal")), "yield_to_trade": bool(r.get("yield_to_trade")),
                        **res})
    if any(f["trade_signal"] for f in out):
        for f in out:
            if f["yield_to_trade"]:
                f["conflict"] = True
                f["action_hint"] = "仅普通展示可豁免，本次交易语境须复核"
    return out


# ---------- 案例库 ----------

_NEVER = "(?!)"
PLACEHOLDERS = {"{BRAND}": "own_brands", "{OWN_DOMAIN}": "own_domains", "{PAID_TIER}": "paid_tiers",
                "{EXTRA_WHITELIST}": "extra_whitelist"}


def load_profile(path) -> dict:
    p = Path(path) if path else None
    if not p or not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("profile.json 必须是对象")
    return data


def _expand(pattern: str, profile: dict) -> str:
    for ph, key in PLACEHOLDERS.items():
        if ph in pattern:
            vals = [v for v in profile.get(key) or [] if v]
            pattern = pattern.replace(ph, "(?:" + "|".join(vals) + ")" if vals else _NEVER)
    return pattern


def load_rules(path=RULES_PATH, profile: dict | None = None, state: dict | None = None) -> dict:
    """规则包（只读）+ profile（品牌词、平台禁令、覆盖、追加规则、词族扩充）+ 校准状态（只附统计）。"""
    rules = json.loads(Path(path).read_text(encoding="utf-8"))
    profile = profile or {}
    rules["families"] = {k: list(v) + list((profile.get("families_extra") or {}).get(k, []))
                         for k, v in rules["families"].items()}
    rules["rules"] = [dict(r) for r in rules["rules"]] + [dict(r, origin="profile") for r in profile.get("rules_extra") or []]
    alias = {old: r["id"] for r in rules["rules"] for old in r.get("legacy_ids", [])}
    alias.update({k: v for k, v in (profile.get("legacy_ids") or {}).items() if v})
    overrides = {alias.get(k, k): v for k, v in (profile.get("rule_overrides") or {}).items()}
    blocked = [p for p in profile.get("brand_blocked_platforms") or [] if p]
    for r in rules["rules"]:
        missing = [k for k in r.get("requires_profile", []) if not profile.get(k)]
        if r.get("platforms") == ["{BRAND_BLOCKED_PLATFORMS}"]:
            r["platforms"] = blocked
            if not blocked:
                missing.append("brand_blocked_platforms")
        if r.get("exclude_platforms") == ["{BRAND_BLOCKED_PLATFORMS}"]:
            r["exclude_platforms"] = blocked
        if missing:
            r["disabled"], r["disabled_reason"] = True, "profile 未配置 " + "、".join(missing)
        if r.get("patterns"):
            r["patterns"] = [_expand(x, profile) for x in r["patterns"]]
        if r["id"] in overrides:
            o = overrides[r["id"]]
            r.update({k: v for k, v in o.items() if k != "thresholds"})
            if "thresholds" in o:
                r["thresholds"] = {**r.get("thresholds", {}), **o["thresholds"]}
    rules["legacy_alias"] = alias
    rules["profile_loaded"] = bool(profile)
    if state:
        rules["calibration_state"] = state
    return rules


def canonical_id(rules: dict, rule_id: str) -> str:
    return rules.get("legacy_alias", {}).get(rule_id, rule_id)


def load_state(path) -> dict:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def atomic_write_json(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=p.parent, delete=False, encoding="utf-8", suffix=".tmp") as tmp:
        tmp.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    Path(tmp.name).replace(p)


def load_cases(path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def save_cases(cases: list[dict], path):
    p = Path(path)
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    tmp.replace(p)


def corpus_path(case_id: str, corpus_dir) -> Path:
    return Path(corpus_dir) / f"{hashlib.sha1(case_id.encode('utf-8')).hexdigest()[:16]}.json.gz"


def save_corpus(case_id: str, doc: Doc, corpus_dir) -> str:
    Path(corpus_dir).mkdir(parents=True, exist_ok=True)
    p = corpus_path(case_id, corpus_dir)
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as tmp:
        tmp.write(gzip.compress(json.dumps(doc.to_corpus(), ensure_ascii=False).encode()))
    Path(tmp.name).replace(p)
    return p.name


def load_case_doc(case: dict, corpus_dir) -> Doc:
    p = Path(corpus_dir) / case["corpus_ref"] if case.get("corpus_ref") else None
    d = {}
    if p:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            d = json.load(f)
    d["title"] = case.get("title") or d.get("title", "")
    return Doc.from_corpus(d, cover_sha256=case.get("cover_sha256"), platform=case.get("platform", "xhs"),
                           published_at=case.get("published_at"), account=case.get("account", "default"))


def case_doc_loader(corpus_dir):
    cache = {}

    def f(case):
        if case["id"] not in cache:
            cache[case["id"]] = load_case_doc(case, corpus_dir)
        return cache[case["id"]]
    return f


def case_text_loader(corpus_dir, docs=None):
    docs = docs or case_doc_loader(corpus_dir)
    return lambda case: docs(case).sub_text()


def family_density(doc: Doc, families: dict, name: str, t0=None, t1=None) -> float:
    rx = _rx(families[name])
    txt = norm(doc.sub_text(t0, t1))
    n = len(rx.findall(txt))
    return round(n / doc.minutes, 3) if t1 is None else n


def feature_summary(doc: Doc, rules: dict, findings: list[dict]) -> dict:
    fam = rules["families"]
    return {"duration_s": round(doc.duration, 1), "has_sub": bool(doc.cues), "has_ocr": doc.ocr is not None, "has_cover": doc.cover is not None,
            "ocr_frames": len(doc.ocr or []),
            "ops_per_min": family_density(doc, fam, "ops") if doc.cues else None,
            "dev_per_min": family_density(doc, fam, "dev") if doc.cues else None,
            "open30_ops": family_density(doc, fam, "ops", 0, 30) if doc.cues else None,
            "open30_dev": family_density(doc, fam, "dev", 0, 30) if doc.cues else None,
            "rule_hits": sorted({f["rule_id"] for f in findings})}


def percentile(vals, q):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return round(vals[lo] + (vals[hi] - vals[lo]) * (k - lo), 3)


def compute_baseline(cases, families, platform="xhs", *, sensitivity=False, docs=None):
    cases, _ = independent(cases, platform, sensitivity=sensitivity)
    out = {}
    for fam in families:
        key = f"{fam}_per_min"
        def value(c):
            if docs is None:
                return (c.get("features") or {}).get(key)
            doc = docs[c["id"]]
            return family_density(doc, families, fam) if doc.cues else None
        ok = [value(c) for c in cases if outcome(c) == "ok"]
        bad = [value(c) for c in cases if outcome(c) == "bad"]
        ok = [v for v in ok if v is not None]
        bad = [v for v in bad if v is not None]
        out[fam] = {"ok_n": len(ok), "ok_median": percentile(ok, 0.5), "ok_p90": percentile(ok, 0.9),
                    "ok_max": max(ok) if ok else None, "throttled_n": len(bad),
                    "throttled_median": percentile(bad, 0.5)}
    return out


MIN_BASELINE_SAMPLES = 5


def load_samples(dd: "DataDir") -> list[dict]:
    p = dd.samples
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def resolve_baseline(rules: dict, history: list[dict], dd: "DataDir | None", platform: str) -> tuple[dict, str, int]:
    """个人已核历史 ≥5 题 > init 导入字幕 ≥5 条 > 规则包参考基线。返回 (基线, 来源, 样本数)。"""
    fam = rules["families"]
    hist = compute_baseline(history, fam, platform)
    n_hist = (hist.get("ops") or {}).get("ok_n") or 0
    if n_hist >= MIN_BASELINE_SAMPLES:
        return hist, "personal_history", n_hist
    samples = [x for x in (load_samples(dd) if dd else []) if x.get("platform") in (platform, "all", None)]
    if len(samples) >= MIN_BASELINE_SAMPLES:
        docs = [load_case_doc(x, dd.corpus) for x in samples]
        out = {}
        for name in fam:
            vals = [family_density(d, fam, name) for d in docs if d.cues]
            out[name] = {"ok_n": len(vals), "ok_median": percentile(vals, 0.5), "ok_p90": percentile(vals, 0.9),
                         "ok_max": max(vals) if vals else None, "throttled_n": 0, "throttled_median": None}
        return out, "personal_init", len(samples)
    ref = rules.get("reference_baseline") or {}
    out = {name: {"ok_n": 0, "ok_median": None, "ok_p90": (ref.get(name) or {}).get("ok_p90"), "ok_max": None,
                  "throttled_n": 0, "throttled_median": None} for name in fam}
    return out, "reference", len(samples)


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def timer():
    t = time.perf_counter()
    return lambda: round(time.perf_counter() - t, 2)
