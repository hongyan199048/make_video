#!/usr/bin/env python3
"""首次使用：doctor 检查运行环境与可用档位；init 导入 5–10 条字幕建个人基线，并按需写入 profile.json。

  doctor  只读检查 Python、ffmpeg、ffprobe、swiftc 与数据目录
  init    导入字幕（内容哈希去重，可重复执行），合并写入 profile.json；--dry-run 只预览
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opc_core as core  # noqa: E402

LIST_KEYS = {"brand": "own_brands", "domain": "own_domains", "paid_tier": "paid_tiers",
             "blocked_platform": "brand_blocked_platforms", "whitelist": "extra_whitelist"}


def cmd_doctor(a) -> int:
    ok_py = sys.version_info >= (3, 10)
    tools = {name: bool(shutil.which(name)) for name in ("ffmpeg", "ffprobe", "swiftc")}
    dd = core.DataDir(a.data_dir)
    writable = os.access(dd.root if dd.root.exists() else dd.root.parent if dd.root.parent.exists() else Path.home(), os.W_OK)
    tiers = ["标题/简介/字幕快检" + ("" if ok_py else "（需要 Python 3.10+）")]
    if tools["ffmpeg"] and tools["ffprobe"]:
        tiers.append("画面动态度")
    if core.ocr_available() and tools["swiftc"] and tools["ffmpeg"] and tools["ffprobe"]:
        tiers.append("内置画面与封面 OCR 深检")
    else:
        tiers.append("画面文字：用 --ocr-json / --cover-json 导入外部 OCR 结果（内置 OCR 仅 macOS + swiftc）")
    samples = core.load_samples(dd)
    report = {"python": sys.version.split()[0], "python_ok": ok_py, "os": sys.platform, "tools": tools,
              "data_dir": str(dd.root), "data_dir_writable": writable, "profile": dd.profile.exists(),
              "baseline_samples": len(samples), "available": tiers}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok_py and writable else 1


def collect(a) -> list[Path]:
    files = [Path(x) for x in a.srt or []]
    if a.srt_dir:
        d = Path(a.srt_dir)
        if not d.is_dir():
            raise ValueError(f"目录不存在：{d}")
        files += sorted(p for p in d.iterdir() if p.suffix.lower() in (".srt", ".txt"))
    for f in files:
        if not f.exists():
            raise ValueError(f"文件不存在：{f}")
    return files


def merge_profile(old: dict, a) -> dict:
    new = dict(old)
    for arg, key in LIST_KEYS.items():
        vals = getattr(a, arg) or []
        if vals:
            new[key] = list(dict.fromkeys(list(old.get(key) or []) + vals))
    if a.viral_views and a.normal_views:
        new["status_thresholds"] = {"viral": a.viral_views, "normal": a.normal_views}
    return new


def cmd_init(a) -> int:
    dd = core.DataDir(a.data_dir)
    files = collect(a)
    existing = {x["hash"] for x in core.load_samples(dd)}
    added, skipped, empty = [], 0, []
    for f in files:
        cues, dur = core.parse_subtitle(f)
        if not cues:
            empty.append(f.name)
            continue
        text = core.compact(" ".join(c[2] for c in cues))
        h = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
        if h in existing:
            skipped += 1
            continue
        existing.add(h)
        added.append((h, f.name, core.Doc(cues=cues, duration=dur)))
    profile_old = core.load_profile(dd.profile)
    profile_new = merge_profile(profile_old, a)
    total = len(existing)
    status = "个人基线" if total >= core.MIN_BASELINE_SAMPLES else f"仍用参考基线（还差 {core.MIN_BASELINE_SAMPLES - total} 条）"
    print(f"数据目录 {dd.root}")
    print(f"新增 {len(added)} 条，重复跳过 {skipped} 条，空字幕 {len(empty)} 条；累计 {total} 条 → {status}。")
    if profile_new != profile_old:
        print("profile.json 将更新：" + ", ".join(k for k in profile_new if profile_new.get(k) != profile_old.get(k)))
    if a.dry_run:
        print("dry-run：未写入任何文件。")
        return 0
    dd.root.mkdir(parents=True, exist_ok=True)
    rows = core.load_samples(dd)
    for h, name, doc in added:
        ref = core.save_corpus("init-" + h, doc, dd.corpus)
        rows.append({"hash": h, "name": name, "platform": a.platform, "corpus_ref": ref, "added_at": core.now_iso()})
    if added:
        tmp = dd.samples.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        tmp.replace(dd.samples)
    if profile_new != profile_old or not dd.profile.exists():
        core.atomic_write_json(dd.profile, profile_new)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="xhs-check 首次使用")
    p.add_argument("--data-dir", help="个人数据目录；默认 XHS_CHECK_HOME 或 ~/.xhs-check")
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("doctor")
    s = sp.add_parser("init")
    s.add_argument("--srt", action="append", help="单个 .srt/.txt，可重复")
    s.add_argument("--srt-dir", help="批量导入目录下的 .srt/.txt")
    s.add_argument("--platform", default="all", choices=core.PLATFORMS + ["all"], help="这些字幕适用的平台基线")
    s.add_argument("--brand", action="append", help="自家产品或品牌名（正则），用于导流检测和顶栏放行")
    s.add_argument("--domain", action="append", help="自家网站域名（正则，点号写成 \\.）")
    s.add_argument("--paid-tier", action="append", help="自家付费档位字样（正则），如 pro ?会员")
    s.add_argument("--blocked-platform", action="append", choices=core.PLATFORMS, help="明确禁止提及自家品牌/外链的平台")
    s.add_argument("--whitelist", action="append", help="补充放行的工具或模型名（正则）")
    s.add_argument("--viral-views", type=int, help="爆款播放分档（按你的账号量级）")
    s.add_argument("--normal-views", type=int, help="正常播放分档")
    s.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    if sys.version_info < (3, 10):
        print("需要 Python 3.10+", file=sys.stderr)
        return 2
    try:
        if a.cmd == "init" and not (a.srt or a.srt_dir or any(getattr(a, k) for k in LIST_KEYS)
                                    or a.viral_views):
            p.error("init 至少需要 --srt/--srt-dir 或一项 profile 参数")
        return {"doctor": cmd_doctor, "init": cmd_init}[a.cmd](a)
    except (ValueError, OSError) as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
