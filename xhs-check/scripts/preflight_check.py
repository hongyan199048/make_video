#!/usr/bin/env python3
"""发前过审/限流预检。快检只扫文本、字幕与案例库；给 --video/--cover 时追加 Vision OCR 深检。

退出码：0=PASS，10=WARN，20=BLOCK，2=参数错误，3=运行失败（如 OCR 不可用）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opc_core as core  # noqa: E402

EXIT = {"PASS": 0, "WARN": 10, "BLOCK": 20}
SCREEN_REVIEW = ("运营首次定位可能不全。发前与重发前必须全片排查画面边缘 Dock 栏和任务栏、所有切屏瞬间、侧栏和文件列表，"
                 "不要只改被点名的一处。录屏前开启自动隐藏，剪辑时裁掉露出的边栏与顶部菜单栏。")
PROVENANCE = {"platform_text": "平台明文", "platform_policy": "平台政策或审核回执", "author_observation": "作者单账号观察，非平台规则",
              "user_declared": "你在 profile 中声明", "internal_convention": "运营约定，平台阈值未知",
              "heuristic": "经验启发，待你的数据校准"}
LAYER_ORDER = ["hard_block", "high_risk_empirical", "context_warn", "hypothesis", "falsified_whitelist"]


def build_doc(a) -> tuple[core.Doc, dict]:
    timings = {}
    cues, dur = ([], 0.0)
    if a.srt:
        cues, dur = core.parse_subtitle(a.srt)
    doc = core.Doc(a.title, a.desc, a.tags, cues, dur, platform=a.platform, published_at=a.publish_at, account=a.account,
                   commercial_mode=getattr(a, "commercial_mode", "organic"))
    if a.ocr_json:
        doc.ocr = json.loads(Path(a.ocr_json).read_text(encoding="utf-8"))
        if doc.ocr and "weight_s" in doc.ocr[0]:
            doc.duration = max(f["t"] + f.get("weight_s", 0) for f in doc.ocr if f.get("regular", True))
    if a.video and not core.ocr_available():
        timings["video_ocr_skipped"] = "内置画面 OCR 仅支持 macOS；可用 --ocr-json 导入外部 OCR 结果"
    elif a.video:
        t = core.timer()
        meta = {}
        doc.ocr = core.ocr_video(a.video, a.ocr_interval, meta=meta, dense_edges=a.dense_edges, all_frames=a.all_frames)
        timings["video_ocr_s"] = t()
        timings.update(meta)
        doc.duration = meta["duration_s"]
    if a.video and a.motion:
        t = core.timer()
        try:
            doc.motion = core.visual_motion(a.video)
        except Exception as e:  # noqa: BLE001  动态只是测量，失败不影响预检
            doc.motion = {"error": str(e)[:300]}
        timings["visual_motion_s"] = t()
    if a.cover_json:
        doc.cover = json.loads(Path(a.cover_json).read_text(encoding="utf-8"))
    if a.cover and not core.ocr_available():
        timings["cover_ocr_skipped"] = "内置封面 OCR 仅支持 macOS；可用 --cover-json 导入外部 OCR 结果"
    elif a.cover:
        t = core.timer()
        doc.cover = core.ocr_image(a.cover)
        timings["cover_ocr_s"] = t()
    return doc, timings


def run(a) -> dict:
    total = core.timer()
    dd = core.DataDir(a.data_dir or (Path(a.cases).parent if a.cases else None))
    profile = core.load_profile(a.profile or dd.profile)
    state = core.load_state(dd.state)
    rules = core.load_rules(a.rules, profile, state)
    cases_path = Path(a.cases) if a.cases else dd.cases
    cases = core.load_cases(cases_path)
    if a.exclude_case:
        cases = [c for c in cases if c["id"] not in set(a.exclude_case)]
    doc, timings = build_doc(a)
    history = list(core.history_before(cases, doc, require_result=True))
    rules["baseline"], baseline_source, baseline_n = core.resolve_baseline(rules, history, dd, a.platform)
    if a.save_cover_ocr and doc.cover is not None:
        Path(a.save_cover_ocr).write_text(json.dumps(doc.cover, ensure_ascii=False), encoding="utf-8")
    if a.save_ocr and doc.ocr is not None:
        Path(a.save_ocr).write_text(json.dumps(doc.ocr, ensure_ascii=False), encoding="utf-8")
    corpus_dir = cases_path.parent / "corpus"
    case_doc = core.case_doc_loader(corpus_dir)
    ctx = {"cases": cases, "case_text": core.case_text_loader(corpus_dir, case_doc), "case_doc": case_doc,
           "calibrated_rules": calibrated_rules(state, a.platform, rules)}
    t = core.timer()
    findings = core.evaluate(rules, doc, ctx, include_ops=not a.no_ops)
    timings["rules_s"] = t()
    if baseline_source == "reference":
        for f in findings:
            if f["detector"] == "family_density":
                f["layer"] = "hypothesis"
                f["baseline_note"] = "当前使用参考基线（作者账号聚合值），未建个人基线，只作观察"
    unchecked = [{"rule_id": r["id"], "title": r["title"], "reason": r["disabled_reason"]}
                 for r in rules["rules"] if r.get("disabled_reason") and (a.platform in r.get("platforms", []) or "all" in r.get("platforms", []) or not r.get("platforms"))]
    check_screen = a.platform in ("xhs", "all")
    if check_screen and not core.NEEDS["edges"](doc):
        unchecked.append({"rule_id": "CW-XHS-DESKTOP-EDGE", "title": "桌面边缘",
                          "reason": "边缘采样不足，请人工复查 Dock 栏和任务栏"})
    if rules["baseline"].get("ops", {}).get("ok_p90") is None:
        unchecked.append({"rule_id": "CW-OPS-FAMILY-DENSITY", "title": "运营词族密度", "reason": "无个人基线，参考基线也缺失"})
    t = core.timer()
    parent, parent_reason = find_parent(a, cases, doc, case_doc)
    overlap = None
    if parent is not None and doc.cues:
        overlap = core.source_overlap(doc, case_doc(parent), parent["id"])
        overlap["parent_reason"] = parent_reason
    timings["source_overlap_s"] = t()
    ops_skipped_for_derived = bool(a.no_ops and parent is not None)
    by = {k: [f for f in findings if f["layer"] == k] for k in LAYER_ORDER}
    missing = [name for name, frames in [("video_ocr", doc.ocr), ("cover_ocr", doc.cover)]
               if not core.regular_frames(frames)]
    metadata = {"video": core.ocr_summary(doc.ocr), "cover": core.ocr_summary(doc.cover)}
    errors = sum(len(m["errors"]) for m in metadata.values())
    incomplete = errors or (a.video and "video_ocr" in missing) or any(v is not None and not core.regular_frames(v) for v in [doc.ocr, doc.cover])
    conflicts = [f for f in by["falsified_whitelist"] if f.get("conflict")]
    for f in by["high_risk_empirical"]:
        if f["provisional"]:
            f["review_reason"] = "暂定高风险（样本不足 3 题，非已证实平台红线）"
    if by["hard_block"] or (a.strict and any(not f["provisional"] for f in by["high_risk_empirical"])):
        verdict = "BLOCK"
    elif by["high_risk_empirical"] or by["context_warn"] or incomplete or conflicts or ops_skipped_for_derived:
        verdict = "WARN"
    else:
        verdict = "PASS"
    base = rules["baseline"].get("ops", {})
    feats = core.feature_summary(doc, rules, findings)
    # 以下三项只记录，不参与 PASS/WARN/BLOCK。
    feats["visual_motion"] = getattr(doc, "motion", None)
    feats["source_overlap"] = overlap
    feats["content_type"] = a.content_type
    review_required = verdict == "WARN" or bool(by["high_risk_empirical"] or conflicts)
    if a.export_review_pack:
        dest = Path(a.export_review_pack)
        dest.mkdir(parents=True, exist_ok=True)
        anchors = sorted({sample["time_s"] for f in findings if f["layer"] != "falsified_whitelist"
                          for sample in f["samples"] if sample.get("time_s") is not None})
        pack = {"title": doc.title, "description": doc.desc, "tags": doc.tags,
                "cover": doc.cover, "cues": doc.cues, "video": a.video, "frames": doc.ocr,
                "windows_s": [[max(0, t-10), min(doc.duration or t+10, t+10)] for t in anchors]}
        (dest/"context.json").write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    timings["total_s"] = total()
    return {
        "schema_version": core.SCHEMA_VERSION, "rules_version": rules.get("rules_version"),
        "data_dir": str(dd.root), "profile_loaded": rules["profile_loaded"],
        "baseline_source": baseline_source, "baseline_samples": baseline_n, "unchecked": unchecked,
        "screen_review": SCREEN_REVIEW if check_screen else None,
        "verdict": verdict, "exit_code": EXIT[verdict], "platform": a.platform,
        "mode": "deep" if core.regular_frames(doc.ocr) else ("partial" if a.cover or a.cover_json or a.ocr_json or a.video else "fast"),
        "missing_channels": missing, "ocr_metadata": metadata, "strict": a.strict,
        "conflicts": conflicts, "review_required": review_required, "stage": "script_evidence",
        "ops_skipped_for_derived": ops_skipped_for_derived,
        "ops_skipped_warning": (f"已用 --no-ops 跳过同源检查，但本片派生自 {parent['id']}（{parent_reason}），"
                                "结果不能当作全项通过，请去掉 --no-ops 重跑") if ops_skipped_for_derived else None,
        "inputs": {"title": a.title, "account": a.account, "publish_at": a.publish_at, "srt": a.srt, "video": a.video,
                   "cover": Path(a.cover).name if a.cover else None,
                   "derived_from": a.derived_from, "no_ops": a.no_ops, "commercial_mode": a.commercial_mode,
                   "ocr_interval_s": a.ocr_interval if a.video and not a.all_frames else None},
        "coverage": {"missing_channels": missing, "ocr_errors": errors, "subtitle_cues": len(doc.cues), "duration_s": round(doc.duration, 1),
                     "ocr_frames": len(doc.ocr) if doc.ocr is not None else None,
                     "cover_ocr": bool(core.regular_frames(doc.cover)),
                     "history_cases": sum(1 for _ in core.history_before(cases, doc, include_declared=a.platform == "xhs"))},
        "features": feats,
        "baseline_ops_per_min": {"this": feats["ops_per_min"], "ok_median": base.get("ok_median"),
                                 "ok_p90": base.get("ok_p90"), "throttled_median": base.get("throttled_median")},
        "findings": [f for f in findings if f["layer"] != "falsified_whitelist"],
        "whitelisted": [f for f in by["falsified_whitelist"] if not f.get("conflict")],
        "timings": timings,
    }


def calibrated_rules(state: dict, platform: str, rules: dict) -> set:
    """用户本地校准中独立异常题 ≥ 门槛的规则，置信度封顶可放宽到 70%。"""
    minimum = rules["lifecycle"].get("min_throttled_topics", 3)
    metrics = (state.get("metrics_by_platform") or {}).get(platform) or {}
    return {core.canonical_id(rules, k) for k, m in metrics.items() if (m.get("n_throttled_topics") or 0) >= minimum}


def find_parent(a, cases, doc, case_doc):
    """母片：显式 --derived-from 优先，否则取在先异常记录中新版包含度最高且 ≥0.6 的一条。只用于测量与流程守卫。"""
    if a.derived_from:
        hit = next((c for c in cases if c["id"] == a.derived_from), None)
        if hit is None:
            raise ValueError(f"--derived-from 找不到案例 {a.derived_from}")
        return hit, "--derived-from"
    if not doc.cues:
        return None, None
    text, best = doc.sub_text(), (0.0, None)
    for c in core.history_before(cases, doc, require_result=True):
        if core.outcome(c) != "bad" or not c.get("corpus_ref"):
            continue
        cip = core.similarity(text, case_doc(c).sub_text())["child_in_parent"]
        if cip >= 0.6 and cip > best[0]:
            best = (cip, c)
    return (best[1], "历史异常记录同源") if best[1] else (None, None)


BASELINE_TEXT = {
    "personal_history": "运营词密度对照你的 {n} 条已核历史。",
    "personal_init": "运营词密度对照你 init 导入的 {n} 条字幕（个人基线）。",
    "reference": "当前使用参考基线：个人样本 {n} 条，少于 5 条，运营词密度只作观察。可用 setup.py init 导入 5–10 条字幕建个人基线。",
}


def to_md(r: dict) -> str:
    c = r["coverage"]
    channel = {"video_ocr": "视频画面", "cover_ocr": "封面"}
    scope = {"ocr": "画面", "cover": "封面", "subtitle": "字幕", "title": "标题", "desc": "正文", "tags": "标签", "ops": "发布记录", "inputs": "发布声明"}
    missing = "、".join(channel[k] for k in r["missing_channels"]) or "无"
    lines = [f"# 第一步 · 脚本取证 {r['verdict']}（{r['platform']}）", "",
             f"字幕 {c['subtitle_cues']} 条，视频抽帧 {c['ocr_frames'] or 0} 张，未查通道 {missing}。"
             f"同平台同账号有 {c['history_cases']} 条在先发布记录。",
             "下一步由 AI 通读规则与上下文，按证据标尺说明风险、改法和判断置信度。脚本命中不等于限流。",
             BASELINE_TEXT[r["baseline_source"]].format(n=r["baseline_samples"]), ""]
    if r.get("screen_review"):
        lines.append(r["screen_review"])
    brand = [u for u in r["unchecked"] if "profile" in u["reason"]]
    other = [u for u in r["unchecked"] if u not in brand]
    if brand:
        lines.insert(-1, f"未启用：自家品牌/域名相关 {len(brand)} 条规则（profile 未配置，可用 setup.py init --brand/--domain 补）。")
    if other:
        lines.insert(-1, "未检查：" + "；".join(f"{u['title']}（{u['reason']}）" for u in other) + "。")
    if r.get("ops_skipped_for_derived"):
        lines[1:1] = ["", f"> ⚠️ ops_skipped_for_derived=true：{r['ops_skipped_warning']}"]
    f = r["features"]
    o, m = f.get("source_overlap"), f.get("visual_motion")
    if o:
        lines.append(f"- 同源测量（只记录）：母片 {o['parent_id']}，母片保留率 parent_coverage {o['parent_coverage']}，"
                     f"开头同 {o['opening_same_s']}s，新版含于母片 {o['child_in_parent']}，Jaccard {o['jaccard']}。")
    if m and not m.get("error"):
        lines.append(f"- 画面动态（只记录）：低动态占比 {m['static_ratio']}，前 5 秒平均帧差 {m['first5s_motion']}"
                     f"（{'有' if m['first5s_has_motion'] else '无'}明显变化），最长静止 {m['max_static_span_s']}s。")
    elif m:
        lines.append(f"- 画面动态未算出：{m['error']}")
    for key, meta in r["ocr_metadata"].items():
        if meta["sampled"]:
            mean = meta["confidence_mean"]
            score = f"{mean:.1%}" if mean is not None else "未知"
            lines.append(f"- {channel[key+'_ocr']}常规有效帧 {meta['regular_valid']}，文字识别平均置信度 {score}。")
            for err in meta["errors"]:
                lines.append(f"- {core._fmt_t(err['t'])} 识别失败，{err['error']}")
    if r["conflicts"]:
        lines.append("普通展示与付款提示同时出现，应先核对去向，暂不豁免。")
    headings = ["硬拦截", "高风险待复核", "需要看上下文", "仅作观察"]
    for layer, heading in zip(LAYER_ORDER, headings):
        items = [f for f in r["findings"] if f["layer"] == layer]
        if not items:
            continue
        lines.extend(["", f"## {heading}"])
        for f in items:
            m = f["metrics"]
            lines.extend(["", f"**{f['title']}**"])
            lines.append(f"来源 {PROVENANCE.get(f['provenance'], f['provenance'])} · 置信度上限 {f['confidence_cap_pct']}%"
                         + (f" · {f['baseline_note']}" if f.get("baseline_note") else ""))
            if f["provisional"]:
                lines.append(f"{f['review_reason']} · provisional=true")
            if layer == "hard_block":
                lines.append("依据为" + f["evidence_level"] + "，须核对原文。")
            if m.get("ocr_frames"):
                lines.append(f"- {m['ocr_frames']}/{m['ocr_regular_total']} 个常规帧命中，"
                             f"占 {m['ocr_frame_ratio']:.1%}。首末命中 {m['ocr_span']}，中间可能有间断。")
            if "per_min" in m and "threshold" in m:
                lines.append(f"- 每分钟 {m['per_min']} 次，同平台对照 P90 为 {m['threshold']}。")
            for sample in (f["samples"] if "ocr_segments_s" in m else f["samples"][:4]):
                where = sample.get("t") or ""
                if sample.get("cue_ranges"):
                    where = core._span([sample["cue_ranges"][0][0], sample["cue_ranges"][-1][1]])
                lines.append(f"- {scope.get(sample['scope'], '')} {where}　{sample['text']}")
            if f["counterexamples"]:
                lines.append(f"- 反例　{f['counterexamples'][0]}")
            if layer != "hypothesis":
                lines.append(f"- 复核方向　{f['action_hint']}")
    if r["whitelisted"]:
        lines.extend(["", "## 普通展示的反例"])
        for f in r["whitelisted"]:
            lines.append(f"- {f['title']}。{'、'.join(f['counterexamples'][:1])}")
    return "\n".join(lines) + "\n"


def parser():
    p = argparse.ArgumentParser(description="xhs-check 发前预检")
    p.add_argument("--platform", default="xhs", choices=core.PLATFORMS + ["all"])
    p.add_argument("--data-dir", help="个人数据目录（profile.json、cases.jsonl、corpus/）；默认 XHS_CHECK_HOME 或 ~/.xhs-check")
    p.add_argument("--profile", help="覆盖 profile.json 路径")
    p.add_argument("--account", default="default")
    p.add_argument("--dense-edges", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--title", default="")
    p.add_argument("--desc", default="")
    p.add_argument("--tags", default="")
    p.add_argument("--srt", help=".srt 或 .txt")
    video = p.add_mutually_exclusive_group()
    video.add_argument("--video", help="开启视频抽帧 OCR 深检")
    p.add_argument("--all-frames", action="store_true", help="对 --video 逐帧 OCR，耗时和临时空间随帧数增加")
    p.add_argument("--ocr-interval", type=float, default=3.0)
    video.add_argument("--ocr-json", help="复用已保存的 OCR 结果（--save-ocr 产出）")
    p.add_argument("--save-ocr", help="把本次视频 OCR 结果存成 JSON，供 record_outcome 回灌复用")
    cover = p.add_mutually_exclusive_group()
    cover.add_argument("--cover")
    cover.add_argument("--cover-json")
    p.add_argument("--save-cover-ocr")
    p.add_argument("--export-review-pack", help="导出本地盲评上下文与前后各 10 秒定位窗口")
    p.add_argument("--publish-at", help="计划发布时间 ISO（默认现在，东八区）")
    p.add_argument("--no-ops", action="store_true", help="跳过同源操作层检查；派生版跳过时报告标 ops_skipped_for_derived")
    p.add_argument("--derived-from", help="母片案例 ID，用于双向同源测量与流程守卫")
    p.add_argument("--commercial-mode", default="organic", choices=core.COMMERCIAL_MODES,
                   help="商业合作方式：organic 无商业合作（默认），pugongying 已走蒲公英报备，unreported 未报备私单")
    p.add_argument("--content-type", choices=["ai_demo", "personal_review", "tool_tutorial", "other"], help="题材标注，只记录")
    p.add_argument("--motion", action=argparse.BooleanOptionalAction, default=True, help="--video 时计算画面动态（只记录）")
    p.add_argument("--exclude-case", action="append", help="对照历史时排除指定案例 ID（回测自身时用）")
    p.add_argument("--strict", action="store_true", help="仅非暂定高风险升级为 BLOCK，暂定项保留 WARN")
    p.add_argument("--rules", default=str(core.RULES_PATH))
    p.add_argument("--cases", help="覆盖案例库路径（默认 <data-dir>/cases.jsonl）")
    p.add_argument("--format", default="md", choices=["md", "json"])
    p.add_argument("--out")
    return p


def main(argv=None) -> int:
    p = parser()
    a = p.parse_args(argv)
    if a.all_frames and not a.video:
        p.error("--all-frames 需要 --video")
    if (a.publish_at and not core.parse_time(a.publish_at)) or not 0 < a.ocr_interval < float("inf"):
        p.error("请检查发布时间和抽帧间隔")
    for f in (a.srt, a.video, a.cover, a.ocr_json, a.cover_json):
        if f and not Path(f).exists():
            print(f"文件不存在：{f}", file=sys.stderr)
            return 2
    if not (a.title or a.desc or a.tags or a.srt or a.video or a.cover or a.ocr_json or a.cover_json):
        print("至少提供 --title/--desc/--srt/--video/--cover 之一", file=sys.stderr)
        return 2
    try:
        dd = core.DataDir(a.data_dir or (Path(a.cases).parent if a.cases else None))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    if a.derived_from and not any(c["id"] == a.derived_from for c in core.load_cases(a.cases or dd.cases)):
        print(f"--derived-from 找不到案例：{a.derived_from}", file=sys.stderr)
        return 2
    try:
        r = run(a)
    except Exception as e:  # noqa: BLE001
        print(f"预检失败：{e}", file=sys.stderr)
        return 3
    text = json.dumps(r, ensure_ascii=False, indent=2) if a.format == "json" else to_md(r)
    if a.export_review_pack:
        (Path(a.export_review_pack)/"evidence.json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"{r['verdict']} → {a.out}")
    else:
        print(text)
    return r["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
