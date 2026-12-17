#!/usr/bin/env python3
"""小红书发后播放诊断。只读本地记录，分发观察与内容复查分开报告。"""
import argparse
import json
import math
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path

import opc_core as core
import preflight_check as preflight


ACTIONS = [
    "用 xhs-check 对成片做全帧 OCR（python3 scripts/preflight_check.py --video input.mp4 --all-frames），核对站外产品官网、域名、定价和购买入口。",
    "逐段核对原声字幕和切屏画面，检查左侧 Dock、底部任务栏常驻图标、顶部菜单栏及文件列表里的微信来源标签。",
    "剪除或遮罩确认的画面露出，修正相关原声和字幕。全片复查通过后，换标题和封面即可当天重发验证。单次恢复正常无法确定哪项改动起效。",
]


def local_history(cases, account, published, hours, exclude):
    matched, totals = [], []
    for case in cases:
        axis = case.get("distribution_axis") or {}
        if (case.get("platform", "xhs") != "xhs" or case.get("account", "default") != account
                or case.get("id") in exclude or case.get("status") == "unpublished"
                or core.outcome(case) != "ok" or axis.get("creator_observed_throttled")):
            continue
        start = core.parse_time(case.get("published_at"))
        if start and start >= published:
            continue
        candidates = []
        for snap in axis.get("metric_snapshots") or []:
            at, value = core.parse_time(snap.get("at")), snap.get("views")
            if start and at and start < at <= published and type(value) is int and value >= 0:
                delta = abs((at - start).total_seconds() / 3600 - hours)
                if delta <= hours * 0.2:
                    candidates.append((delta, value))
        if candidates:
            matched.append(min(candidates)[1])
        else:
            value = (case.get("content_axis") or {}).get("views")
            if value is None:
                value = case.get("views")
            if type(value) is int and value >= 0:
                totals.append(value)
    return ("snapshots", matched) if matched else ("totals", totals)


def diagnose(a, hours, published, thresholds):
    if a.history_views is not None:
        source, values = "history", a.history_views
    elif a.baseline_views is not None:
        source, values = "mean", []
    else:
        cases = core.load_cases(a.cases or core.DataDir(a.data_dir).cases)
        source, values = local_history(cases, a.account, published, hours, a.exclude_case)
    mean = statistics.mean(values) if values else a.baseline_views
    median = statistics.median(values) if values else None
    reference = median if median is not None else mean
    ratio = a.views / reference if reference else None
    notes = ["经验判断，播放量无法证明平台是否限制推荐。", preflight.SCREEN_REVIEW]
    if a.under_100:
        notes.append("后台提示「观看数不足 100，暂时无法分析」只说明分析样本不足。")
    if source == "totals" and values:
        notes.append("仅有累计播放，统计时长未核实。请用 --history-views 补充同龄数据。")
    if values and len(values) < thresholds["min_samples"]:
        notes.append("正常样本较少，暂不判为高度疑似。")
    if source == "mean":
        notes.append("仅按提供的同龄均值比较，无法核实样本量或排除爆款影响。")
    if a.violation_notice:
        level, message = "notice", "已收到违规通知，请先核对通知原文和申诉入口。"
    elif hours < thresholds["observe_hours"]:
        level, message = "early", f"发布时间太短，满 {thresholds['observe_hours']} 小时再看。"
    elif ratio is None:
        level, message = "no_baseline", "缺少有效基线，请提供同龄正常播放列表 --history-views 或均值 --baseline-views。"
    elif source == "totals":
        level, message = "unmatched", "与累计播放相比偏低，待同龄复核。" if ratio < thresholds["low_ratio"] else "缺少同龄数据，暂不判定。"
    elif (hours >= thresholds["suspect_hours"] and ratio <= thresholds["suspect_ratio"]
          and (source == "mean" or len(values) >= thresholds["min_samples"])):
        level, message = "suspected", "明显低于过往基线，高度疑似静默限流。"
    elif ratio < thresholds["low_ratio"]:
        level, message = "low", "播放偏低，继续观察同龄曝光、非粉来源和留存。"
    else:
        level, message = "normal", "播放在正常范围或更高。"
    if not a.violation_notice:
        notes.append("无违规通知不代表没违规。笔记状态正常也可能未获正常推荐。")
    return dict(level=level, message=message, views=a.views, elapsed_hours=hours,
                violation_notice=a.violation_notice, under_100=a.under_100,
                baseline_source=source, samples=len(values) if source != "mean" else None,
                mean=mean, median=median, ratio_to_mean=a.views / mean if mean else None,
                ratio_to_median=a.views / median if median else None, notes=notes,
                actions=ACTIONS if level in ("suspected", "low") or
                (level == "unmatched" and ratio < thresholds["low_ratio"]) else [])


def review(a, published):
    args = preflight.parser().parse_args([])
    for field in ("data_dir", "profile", "account", "cases", "exclude_case", "rules", "video", "srt"):
        setattr(args, field, getattr(a, field))
    args.publish_at = published.isoformat()
    args.all_frames = bool(a.video)
    args.motion = False
    args.no_ops = True
    report = preflight.run(args)
    # 联动结果保留本地核对所需的命中片段，不复述账号与文件路径。
    report.pop("inputs", None)
    report.pop("data_dir", None)
    return report


def markdown(r):
    def percent(x):
        return f"{x:.2%}" if x is not None else "—"

    source = {"mean": "手填均值", "history": "手填正常播放", "snapshots": "同龄快照",
              "totals": "本机累计播放"}[r["baseline_source"]]
    count = f"{r['samples']} 条" if r["samples"] is not None else "样本量未知"
    lines = [f"# 小红书发后诊断 · {r['verdict']}", r["message"],
             f"发布 {r['elapsed_hours']:.3g} 小时，当前 {r['views']} 次观看。",
             f"{source}（{count}），"
             f"均值 {r['mean'] if r['mean'] is not None else '—'}（当前占 {percent(r['ratio_to_mean'])}），"
             f"中位数 {r['median'] if r['median'] is not None else '—'}（当前占 {percent(r['ratio_to_median'])}）。",
             *r["notes"], *(f"{i}. {step}" for i, step in enumerate(r["actions"], 1))]
    if r.get("review"):
        lines.append("## 素材复查（独立于分发判断）")
        if "video_ocr" in r["review"]["missing_channels"]:
            lines.append("画面 OCR 未完成，请用同版成片补查。")
        lines.append(preflight.to_md(r["review"]))
    return "\n\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--views", type=int, required=True)
    age = p.add_mutually_exclusive_group(required=True)
    age.add_argument("--elapsed-hours", type=float)
    age.add_argument("--elapsed-minutes", type=float)
    base = p.add_mutually_exclusive_group()
    base.add_argument("--history-views", type=lambda s: [int(v) for v in s.split(",")], help="同龄正常播放，逗号分隔")
    base.add_argument("--baseline-views", type=float, help="同龄正常播放均值")
    p.add_argument("--violation-notice", action="store_true", help="已收到违规通知")
    p.add_argument("--under-100", action="store_true", help="后台提示观看数不足 100 无法分析")
    p.add_argument("--account", default="default")
    p.add_argument("--exclude-case", action="append", default=[], help="排除当前事件 ID")
    for flag in ("data-dir", "cases", "profile", "video", "srt"):
        p.add_argument("--" + flag)
    p.add_argument("--rules", default=str(core.RULES_PATH))
    p.add_argument("--format", choices=["md", "json"], default="md")
    a = p.parse_args(argv)
    hours = a.elapsed_hours if a.elapsed_hours is not None else a.elapsed_minutes / 60
    if (not 0 <= hours < math.inf or a.views < 0 or any(x < 0 for x in a.history_views or [])
            or a.baseline_views is not None and not 0 < a.baseline_views < math.inf):
        p.error("时长与播放量须为非负有限数，均值须为正数")
    if any(f and not Path(f).is_file() for f in (a.video, a.srt)):
        p.error("请检查成片和字幕文件")
    try:
        core.DataDir(a.data_dir)
        published = datetime.now(core.CST) - timedelta(hours=hours)
    except (ValueError, OverflowError) as e:
        p.error(str(e))
    try:
        rules = json.loads(Path(a.rules).read_text(encoding="utf-8"))
        result = diagnose(a, hours, published, rules["throttle_diagnosis"])
        result["rules_version"] = rules["rules_version"]
        code = 0 if result["level"] == "normal" else 10
        if a.video or a.srt:
            result["review"] = review(a, published)
            code = max(code, result["review"]["exit_code"])
        result.update(exit_code=code, verdict={0: "PASS", 10: "WARN", 20: "BLOCK"}[code])
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) if a.format == "json" else markdown(result))
        return code
    except Exception as e:
        print(f"诊断失败：{e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
