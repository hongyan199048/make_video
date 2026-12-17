#!/usr/bin/env python3
"""发后回灌与规则校准。

  add              登记/更新一条已发布内容（按 id 幂等更新，旧状态进 history）
  import-snapshot  按笔记 ID 优先匹配快照，补充三轴数据，冲突待核
  recalibrate      按平台、独立选题与通道覆盖重算规则命中率和不确定性
  propose-rule     把本地发现的新线索整理成脱敏规则提案（只写本地文件，不上传）
"""
from __future__ import annotations

import argparse
import itertools
from functools import lru_cache
import math
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opc_core as core  # noqa: E402

STATUSES = ["viral", "normal", "low", "throttled", "unknown", "unpublished"]


# 播放分档因账号量级而异，只读 profile.status_thresholds（如 {"viral": 10000, "normal": 2000}）；未配置时不按播放猜状态。
STATUS_THRESHOLDS: dict = {}


def status_from_views(v: int | None, thresholds: dict | None = None) -> str:
    th = thresholds if thresholds is not None else STATUS_THRESHOLDS
    if v is None or not th.get("viral") or not th.get("normal"):
        return "unknown"
    return "viral" if v >= th["viral"] else "normal" if v >= th["normal"] else "low"


DISTRIBUTIONS = ("normal", "followers_only", "low_exposure", "unknown")
REVIEW = ("audit_status", "review_notice", "visibility", "receipt_verified")
DISTRIBUTION = ("impressions_2h", "impressions_24h", "impressions_total", "non_follower_ratio",
                "home_feed_impressions", "creator_observed_throttled", "baseline_ratio",
                "non_follower_ratio_impressions", "non_follower_ratio_views")
CONTENT = ("views", "ctr", "retention_5s", "avg_watch_sec", "likes", "collects", "comments")
RATES = {"non_follower_ratio", "ctr", "retention_5s", "non_follower_ratio_impressions", "non_follower_ratio_views"}
# 小红书观看来源六渠道，比例 0–1 或百分号。
TRAFFIC_SOURCES = ("recommend", "search", "following", "profile", "nearby", "other")
CONTENT_TYPES = ("ai_demo", "personal_review", "tool_tutorial", "other")
OP_TYPES = ("rename_title", "edit_cover", "edit_desc", "delete", "set_private", "republish", "other")
SNAPSHOT_KEYS = {"views": "int", "impressions": "int", "likes": "int", "collects": "int", "comments": "int", "shares": "int",
                 "non_follower_ratio_impressions": "rate", "non_follower_ratio_views": "rate", "ctr": "rate",
                 "retention_5s": "rate", "avg_watch_sec": "float"}
AXES = {"review_axis": REVIEW, "distribution_axis": DISTRIBUTION, "content_axis": CONTENT}


def number(value, key):
    if value is None or value in ("", "-", "--", "—"):
        return None
    raw = str(value).strip().replace(",", "").rstrip("秒s")
    v = float(raw.rstrip("%")) / (100 if raw.endswith("%") else 1)
    if not math.isfinite(v) or v < 0 or (key in RATES and v > 1):
        raise ValueError(f"{key} 数值非法，比例用 0–1 或百分号")
    if key in RATES | {"avg_watch_sec", "baseline_ratio"}:
        return v
    if not v.is_integer():
        raise ValueError(f"{key} 须为整数")
    return int(v)


def patch_event(old, fields):
    """只合并明确提供的字段。审核、分发和内容表现互不推导。"""
    changes = {k: v for k, v in fields.items() if v is not None and v != ""}
    cid = old.get("id") or changes["id"]
    topic = changes.get("topic") or old.get("topic") or old.get("topic_key") or cid
    row = dict(old, id=cid, event_id=cid, topic_key=topic, topic=topic, schema_version=core.SCHEMA_VERSION)
    for key in ("title", "account", "platform", "published_at", "note_id", "asset_id", "publish_method",
                "note", "source", "derived_from", "status", "outcome_at"):
        if key in changes:
            row[key] = changes[key]
    for key, default in dict(platform="xhs", account="default", title="", asset_id=cid, publish_method=None,
                             published_at=None, recorded_at=core.now_iso()).items():
        row.setdefault(key, default)
    for axis, keys in AXES.items():
        current = dict(old.get(axis) or {})
        for key in keys:
            val = changes.get(key, current.get(key, old.get(key)))
            if key in CONTENT + DISTRIBUTION and key != "creator_observed_throttled":
                val = number(val, key)
            current[key] = val
        row[axis] = current
    row["views"] = row["content_axis"]["views"]
    row.setdefault("status", status_from_views(row["views"]))
    dist = row["distribution_axis"]
    dist["status"] = changes.get("distribution", dist.get("status", "unknown"))
    if "distribution" in changes:
        row["legacy_proxy"] = False
    elif "status" in changes or old and "distribution_axis" not in old:
        row["legacy_proxy"] = row["status"] in core.LABELED
    verified = row["review_axis"]["receipt_verified"] is True
    row["review_axis"]["receipt_verified"] = row["receipt_verified"] = verified
    row["evidence_tier"] = "verified_receipt" if verified else "unverified_receipt"
    if old and any(row.get(k) != old.get(k) for k in (*AXES, "status", "views")):
        row["history"] = [*old.get("history", []), {**{k: old.get(k) for k in (*AXES, "status", "views", "outcome_at")},
                                                   "until": core.now_iso()}]
    # 补充统计数值不应把更早已知的分发标签推迟到本次导入时刻。
    label_keys = ("status", "creator_observed_throttled")
    changed_label = any((old.get("distribution_axis") or {}).get(k) != dist.get(k) for k in label_keys)
    if "outcome_at" not in changes and (not old or changed_label or old.get("status") != row["status"]):
        row["outcome_at"] = core.now_iso()
    return row


def ratio(value, key):
    v = number(value, "ctr")  # 按比例口径校验 0–1 或百分号
    if v is None:
        raise ValueError(f"{key} 缺值")
    return round(v, 5)


def kv_pairs(raw, key):
    out = {}
    for part in re.split(r"[,，]\s*", raw.strip()):
        if not part:
            continue
        k, sep, v = part.partition("=") if "=" in part else part.partition(":")
        if not sep:
            raise ValueError(f"{key} 格式为 k=v,k=v")
        out[k.strip()] = v.strip()
    return out


def apply_extras(row, a):
    """新增测量字段：只合并本次提供的键，已有字段与语料一律保留。"""
    feats = dict(row.get("features") or {})
    if a.content_type:
        feats["content_type"] = a.content_type
    if a.preflight_json:
        pre = json.loads(Path(a.preflight_json).read_text(encoding="utf-8")).get("features") or {}
        for key in ("visual_motion", "source_overlap", "content_type"):
            if pre.get(key) is not None and not (key == "content_type" and a.content_type):
                feats[key] = pre[key]
    if feats != (row.get("features") or {}):
        row["features"] = feats
    dist, content = row["distribution_axis"], row["content_axis"]
    if a.traffic_sources:
        src = dict(dist.get("traffic_sources") or {})
        for k, v in kv_pairs(a.traffic_sources, "traffic_sources").items():
            if k not in TRAFFIC_SOURCES:
                raise ValueError(f"traffic_sources 渠道只能是 {'/'.join(TRAFFIC_SOURCES)}")
            src[k] = ratio(v, k)
        if sum(src.values()) > 1.02:
            raise ValueError("traffic_sources 比例合计超过 1")
        dist["traffic_sources"] = src
    if a.snapshot:
        snaps = list(dist.get("metric_snapshots") or [])
        for raw in a.snapshot:
            item = json.loads(raw)
            at = core.parse_time(item.get("at"))
            if not at:
                raise ValueError("metric_snapshots 每条须带 ISO 时间 at")
            snap = {"at": item["at"]}
            pub = core.parse_time(row.get("published_at"))
            snap["age_h"] = round((at - pub).total_seconds() / 3600, 2) if pub else item.get("age_h")
            for k, kind in SNAPSHOT_KEYS.items():
                if item.get(k) not in (None, ""):
                    snap[k] = ratio(item[k], k) if kind == "rate" else number(item[k], "avg_watch_sec" if kind == "float" else "views")
            for k in ("source", "note"):
                if item.get(k):
                    snap[k] = item[k]
            snaps = [x for x in snaps if x.get("at") != snap["at"]] + [snap]
        dist["metric_snapshots"] = sorted(snaps, key=lambda x: core.parse_time(x["at"]))
    if a.retention_curve or a.retention_peer_5s:
        curve = dict(content.get("retention_curve") or {})
        if a.retention_curve:
            pts = sorted((float(k), ratio(v, "retention_curve")) for k, v in kv_pairs(a.retention_curve, "retention_curve").items())
            if any(b[1] > x[1] + 1e-9 for x, b in zip(pts, pts[1:])):
                raise ValueError("留存曲线须随秒数不增")
            curve["points"] = [[s, v] for s, v in pts]
        if a.retention_peer_5s:
            curve["peer_retention_5s"] = ratio(a.retention_peer_5s, "retention_peer_5s")
        content["retention_curve"] = curve
    if a.op_type:
        if not a.op_at or not core.parse_time(a.op_at):
            raise ValueError("--op-type 需配合 ISO 时间 --op-at")
        op = {"type": a.op_type, "at": a.op_at, "from": a.op_from, "to": a.op_to,
              "detail": a.op_detail, "evidence": a.op_evidence, "recorded_at": core.now_iso()}
        op = {k: v for k, v in op.items() if v is not None}
        ops = [x for x in row.get("operations") or [] if (x.get("type"), x.get("at")) != (op["type"], op["at"])]
        row["operations"] = sorted([*ops, op], key=lambda x: core.parse_time(x["at"]))
        # 改题只进操作日志，title 保留发布时版本，避免回放用事后标题。
    return row


def cmd_add(a) -> int:
    rules = core.load_rules(a.rules, a.profile_data)
    cases = core.load_cases(a.cases)
    corpus_dir = Path(a.cases).parent / "corpus"
    index = next((i for i, c in enumerate(cases) if c["id"] == a.id), len(cases))
    old = cases[index] if index < len(cases) else {}
    row = patch_event(old, dict(vars(a), source=Path(a.srt).name if a.srt else None))
    for key in ("published_at", "outcome_at"):
        if row.get(key) and not core.parse_time(row[key]):
            raise ValueError(f"{key} 需要 ISO 时间")
    for key in ("platform", "account", "note_id"):
        if old.get(key) and old[key] != row.get(key):
            raise ValueError(f"同一事件的 {key} 冲突，请核对事件 ID")
    if row.get("note_id") and any(c["id"] != a.id and c.get("platform") == row["platform"] and
                                  c.get("account", "default") == row["account"] and c.get("note_id") == row["note_id"]
                                  for c in cases):
        raise ValueError("笔记已关联其他事件")
    if any((a.srt, a.ocr_json, a.cover_json, a.cover, a.title, a.desc, a.tags)):
        doc = core.load_case_doc(row, corpus_dir)
        for key in ("title", "desc", "tags"):
            if getattr(a, key):
                setattr(doc, key, getattr(a, key))
        if a.srt:
            doc.cues, doc.duration = core.parse_subtitle(a.srt)
            if not doc.cues:
                raise ValueError("字幕为空")
        for key, path in [("ocr", a.ocr_json), ("cover", a.cover_json)]:
            if path:
                frames = json.loads(Path(path).read_text(encoding="utf-8"))
                if not core.regular_frames(frames):
                    raise ValueError(f"{key} 无有效帧")
                setattr(doc, key, frames)
        if a.cover:
            row["cover_sha256"] = doc.cover_sha256 = core.cover_digest(a.cover)
            doc.cover = core.ocr_image(a.cover) if core.ocr_available() else None
            if doc.cover is not None and not core.regular_frames(doc.cover):
                raise ValueError("封面 OCR 失败")
        baseline = core.compute_baseline(list(core.history_before(cases, doc, require_result=True)),
                                         rules["families"], row["platform"])
        hits = core.evaluate(rules, doc, {"baseline": baseline}, include_ops=False)
        row["features"] = {**(old.get("features") or {}), **core.feature_summary(doc, rules, hits)}
        row["corpus_ref"] = core.save_corpus(a.id, doc, corpus_dir)
    row = apply_extras(row, a)
    cases[index:index + 1] = [row]
    core.save_cases(cases, a.cases)
    print(f"{a.id} status={row['status']} distribution={row['distribution_axis']['status']} views={row['views']}")
    return 0


ALIASES = {
    "note_id": ("id", "noteId"), "impressions_total": ("imp", "imp_count", "impressions"),
    "views": ("read_count",), "ctr": ("coverClickRate",), "avg_watch_sec": ("avgsec", "view_time_avg"),
    "collects": ("favs", "fav_count"), "likes": ("like_count",), "comments": ("comment_count",)
}


def read_snapshot(path: Path, platform: str) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "platforms" in data:
        items = data["platforms"].get("xiaohongshu" if platform == "xhs" else platform, {}).get("items", [])
    elif isinstance(data, dict) and "pages" in data:
        if platform != "xhs":
            raise ValueError("小红书原始分页只能导入 xhs")
        items = [n for pg in data["pages"] for n in (pg["data"].get("data") or {}).get("note_infos", [])]
    else:
        items = data if isinstance(data, list) else data["items"]
    out = []
    for item in items:
        if item.get("platform") not in (None, platform, "xiaohongshu" if platform == "xhs" else platform):
            continue
        pub = item.get("pub") or item.get("published_at")
        if item.get("post_time"):
            pub = datetime.fromtimestamp(item["post_time"]/1000, core.CST).isoformat(timespec="minutes")
        row = {"title": item.get("title", ""), "published_at": pub, "account": item.get("account")}
        for key in ("note_id", *REVIEW[:3], *CONTENT, *DISTRIBUTION):
            value = next((item[k] for k in (key, *ALIASES.get(key, ())) if item.get(k) not in (None, "")), None)
            if value is None:
                continue
            if key in CONTENT + DISTRIBUTION and key != "creator_observed_throttled":
                value = number(value, key)
            row[key] = str(value) if key == "note_id" else value
        out.append(row)
    return out


def match_snapshot(item, candidates, min_ratio):
    nid = item.get("note_id")
    if nid:
        exact = [c for c in candidates if str(c.get("note_id") or "") == nid]
        if exact:
            return exact
    near = [c for c in candidates if item["title"] and c.get("title")
            and core.title_ratio(item["title"], c["title"]) >= min_ratio]
    if len(near) == 1:
        c = near[0]
        if (nid and c.get("note_id")) or core.compact(c["title"]) != core.compact(item["title"]):
            return []
        if c.get("published_at") and item.get("published_at"):
            a, b = (core.parse_time(r.get("published_at")) for r in (c, item))
            if not a or not b or abs((a-b).total_seconds()) >= 60:
                return []
    return near


def cmd_import(a) -> int:
    cases = core.load_cases(a.cases)
    items = read_snapshot(Path(a.file), a.platform)
    pool = [c for c in cases if c.get("platform") == a.platform and c.get("account", "default") == a.account
            and c.get("status") != "unpublished"]
    proposed = defaultdict(list)
    pending = []
    for it in items:
        if it.get("account") and it["account"] != a.account:
            continue
        match = match_snapshot(it, pool, a.min_title_ratio)
        if len(match) != 1:
            pending.append((it, [c["id"] for c in match]))
            continue
        proposed[match[0]["id"]].append(it)
    updated = 0
    incoming_ids = Counter(it["note_id"] for group in proposed.values() for it in group if it.get("note_id"))
    for index, c in enumerate(cases):
        items_for_case = proposed.get(c["id"], [])
        if not items_for_case:
            continue
        # 同一批出现 ID 精确匹配和无 ID 同名条目时，先保住唯一 ID 命中。
        direct = [it for it in items_for_case if it.get("note_id") and it["note_id"] == str(c.get("note_id"))]
        if len(direct) == 1:
            pending.extend((it, [c["id"]]) for it in items_for_case if it is not direct[0])
            items_for_case = direct
        if len(items_for_case) != 1 or incoming_ids[items_for_case[0].get("note_id")] > 1:
            pending.extend((i, [c["id"]]) for i in items_for_case)
            continue
        item = dict(items_for_case[0])
        item.pop("title")
        if c.get("published_at"):
            item.pop("published_at")
        if item.get("note_id") and (c.get("note_id") or (c.get("published_at") and items_for_case[0].get("published_at"))):
            item["receipt_verified"] = True
        row = patch_event(c, item)
        if row != c:
            cases[index] = row
            updated += 1
    if updated and not a.dry_run:
        core.save_cases(cases, a.cases)
    print(f"快照 {len(items)} 条，{'预计' if a.dry_run else ''}更新 {updated} 条，待核 {len(pending)} 条")
    for it, ids in pending:
        print(f"待核 {it.get('note_id') or ''}《{it['title']}》候选 {ids or '未唯一精确匹配'}")
    return 0


# ---------------- recalibrate ----------------

FREEZE = "证据不足 / 保持"
MINE_WARNING = "仅人工观察。大量候选词存在多重检验过拟合风险，禁止直接写回规则或参与升级。"


@lru_cache(maxsize=512)
def exact_upper(k, n):
    """双侧 95% Clopper–Pearson 上界，解 P(X≤k|n,p)=0.025。"""
    if not n:
        return None
    if k == n:
        return 1.0
    if not k:
        return round(1 - .025 ** (1/n), 6)
    terms = [math.lgamma(n+1)-math.lgamma(j+1)-math.lgamma(n-j+1) for j in range(k+1)]
    lo, hi = 0., 1.
    for _ in range(52):
        p = (lo + hi) / 2
        lp, lq = math.log(p), math.log1p(-p)
        cdf = math.fsum(math.exp(v+j*lp+(n-j)*lq) for j, v in enumerate(terms))
        if cdf > .025:
            lo = p
        else:
            hi = p
    return round(hi, 6)


def lift(a, n, b, m):
    return round((b/m + .05) / (a/n + .05), 3) if n and m else None


def summarize(votes, minimum):
    ok = [(c, hit) for c, hit in votes if core.outcome(c) == "ok"]
    bad = [(c, hit) for c, hit in votes if core.outcome(c) == "bad"]
    viral = [(c, hit) for c, hit in ok if c.get("status") == "viral"]
    a, n = sum(hit for c, hit in ok), len(ok)
    b, m = sum(hit for c, hit in bad), len(bad)
    ratio = lift(a, n, b, m)
    # 在冻结的命中矩阵上逐题移除，不把重发版递补为新的首发。
    loo = [lift(a-hit, n-1, b, m) for _, hit in ok] + [lift(a, n, b-hit, m-1) for _, hit in bad]
    valid = [v for v in loo if v is not None]
    stable = (len(valid) == len(loo) and all((v > 1, v < 1) == (ratio > 1, ratio < 1) for v in valid)
              if ratio is not None else None)
    return {"evaluable": bool(n and m), "independent_topics": n+m,
            "n_ok": n, "ok_hits": a, "ok_hit_rate": round(a/n, 5) if n else None,
            "n_throttled_topics": m, "throttled_topic_hits": b, "throttled_topic_hit_rate": round(b/m, 5) if m else None,
            "n_viral": len(viral), "viral_hits": sum(hit for _, hit in viral),
            "ok_upper_95": exact_upper(a, n), "throttled_upper_95": exact_upper(b, m), "lift": ratio,
            "leave_one_topic_out": {"valid": len(valid), "total": len(loo), "min_lift": min(valid, default=None),
                                   "max_lift": max(valid, default=None), "direction_stable": stable,
                                   "all_pass_sample_gate": n > 1 and m > minimum},
            "ok_hit_examples": [c.get("title") for c, hit in ok if hit][:4],
            "distribution_counts": dict(Counter((c.get("distribution_axis") or {}).get("status", "unknown")
                                                for c, _ in votes))}


def channel_sets(rule):
    """混合规则主表必须有视频 OCR，文本和封面拆为额外同覆盖层。"""
    scopes = rule["scope"]
    if "ops" in scopes:
        return [("subtitle",)]
    if scopes == ["inputs"]:
        return [("inputs",)]  # 只看发布者声明（如 --commercial-mode），历史记录按默认 organic 计
    groups = []
    if "ocr" in scopes:
        groups.append(("ocr", "subtitle") if "subtitle" in scopes else ("ocr",))
    for scope in ("subtitle", "title", "desc", "cover"):
        if scope in scopes and (scope == "subtitle" or not rule.get("thresholds", {}).get("min_per_min")):
            groups.append((scope,))
    return groups


def restrict(doc, channels):
    available = {"cover_sha256": bool(doc.cover_sha256), "subtitle": bool(doc.cues), "title": bool(doc.title), "desc": bool(doc.desc or doc.tags),
                 "ocr": bool(core.regular_frames(doc.ocr)), "cover": bool(core.regular_frames(doc.cover)),
                 "ops": bool(core.parse_time(doc.published_at)), "inputs": True}
    if not all(available[ch] for ch in channels):
        return None
    return core.Doc(title=doc.title if "title" in channels else "",
                    desc=doc.desc if "desc" in channels else "", tags=doc.tags if "desc" in channels else "",
                    cues=doc.cues if "subtitle" in channels else [], duration=doc.duration,
                    ocr=doc.ocr if "ocr" in channels else None, cover=doc.cover if "cover" in channels else None,
                    platform=doc.platform, published_at=doc.published_at, account=doc.account,
                    cover_sha256=doc.cover_sha256 if "cover_sha256" in channels else None,
                    commercial_mode=doc.commercial_mode)


def rule_metrics(rules, cases, corpus_dir, platform="xhs", *, sensitivity=False, docs=None):
    pool = [c for c in cases if c.get("platform") == platform]
    first, pairs = core.independent(pool, platform, sensitivity=sensitivity)
    if docs is None:
        docs = {c["id"]: core.load_case_doc(c, corpus_dir) for c in pool}
    out = {}
    minimum = rules["lifecycle"].get("min_throttled_topics", 3)
    baseline = core.compute_baseline(pool, rules["families"], platform, sensitivity=sensitivity, docs=docs)
    for r in rules["rules"]:
        strata = {}
        for channels in channel_sets(r):
            one = {"rules": [r], "families": rules["families"]}
            hits = {}
            for c in first + [pair[1] for pair in pairs]:
                doc = restrict(docs[c["id"]], channels)
                if not doc or not core.rule_applicable(r, doc) or r.get("disabled"):
                    continue
                if r["detector"] in core.OPS_DETECTORS and not core.parse_time(doc.published_at):
                    continue
                if r["detector"] == "family_density" and not baseline[r["family"]]["ok_n"]:
                    continue
                ctx = {"baseline": baseline, "cases": pool, "case_text": lambda x: docs[x["id"]].sub_text()}
                hits[c["id"]] = bool(core.evaluate(one, doc, ctx))
            votes = [(c, hits[c["id"]]) for c in first if c["id"] in hits]
            stats = summarize(votes, minimum)
            stats["channels"] = list(channels)
            stats["paired_versions"] = [
                {"first": a["id"] if a else None, "version": b["id"],
                 "first_hit": hits.get(a["id"]) if a else None, "version_hit": hits.get(b["id"])}
                for a, b in pairs]
            if "subtitle" in channels and r["detector"] == "regex":
                rx = core._rx(r["patterns"])
                def density(group):
                    ds = [docs[c["id"]] for c, _ in votes if core.outcome(c) == group]
                    return round(sum(len(rx.findall(core.norm(d.sub_text()))) / d.minutes for d in ds)/len(ds), 3) if ds else None
                stats.update(per_min_ok=density("ok"), per_min_throttled=density("bad"))
            strata["+".join(channels)] = stats
        primary, *others = strata
        out[r["id"]] = {**strata[primary], "provisional": bool(r.get("provisional")),
                        "additional_channels": {key: strata[key] for key in others}}
    return out


def suggest(rule, m, lc):
    minimum = lc.get("min_throttled_topics", 3)
    if (not m.get("evaluable") or not m.get("n_ok") or (m.get("n_throttled_topics") or 0) < minimum
            or m.get("lift") is None):
        return FREEZE
    if rule.get("lock") or rule["layer"] == "hard_block":
        return "锁定 / 保持"
    loo = m.get("leave_one_topic_out", {})
    if not loo.get("direction_stable") or not loo.get("all_pass_sample_gate"):
        return "留一题不稳 / 保持"
    # 建议仅供人工复核，不自动切换层级。白名单需独立反证，不能由缺失数据推断。
    for edge, gate in lc["promote"].items():
        src, dest = edge.split("->")
        if (rule["layer"] == src and m["throttled_topic_hits"] >= gate["min_throttled_topics"]
                and m["n_ok"] >= gate["min_ok_cases"] and m["ok_upper_95"] <= gate["max_ok_hit_rate"]
                and loo["min_lift"] >= gate["min_lift"]):
            return f"人工复核 {dest}（需要新题盲验）"
    return "保持"


STOP = re.compile(r"^[的了是我你他就这那个一也在有和吧呢啊嘛呀们会要说到去来还都很然后其实可以因为所以但是如果]+$")


def mine(cases, corpus_dir, rules, top=25, platform="xhs"):
    first, _ = core.independent(cases, platform)
    docs, ok_ids, thr = {}, [], {}
    for c in first:
        d = core.load_case_doc(c, corpus_dir)
        if not d.cues or not d.title:
            continue
        docs[c["id"]] = core.compact(d.title + d.sub_text())
        if core.outcome(c) == "ok":
            ok_ids.append(c["id"])
        else:
            thr[core.topic(c)] = [c["id"]]
    if not ok_ids or len(thr) < 2:
        return {"warning": MINE_WARNING, "n_throttled_topics": len(thr), "n_ok": len(ok_ids),
                "candidates": [], "cooccur": []}

    def grams(s):
        return {s[i:i + k] for k in (2, 3, 4) for i in range(len(s) - k + 1)}
    ok_df = Counter()
    for i in ok_ids:
        ok_df.update(grams(docs[i]))
    topic_grams = {t: set().union(*(grams(docs[i]) for i in ids)) for t, ids in thr.items()}
    t_df = Counter()
    for g in topic_grams.values():
        t_df.update(g)
    covered = core._rx([p for r in rules["rules"] for p in (r.get("patterns") or [])
                        + [x for v in (r.get("groups") or {}).values() for x in v]] or ["$^"])
    cands = []
    for g, n in t_df.items():
        if n < 2 or STOP.match(g) or g.isdigit():
            continue
        okr = ok_df[g] / max(len(ok_ids), 1)
        if okr > 0.05:
            continue
        per_topic = [max(docs[i].count(g) for i in ids) for ids in thr.values()]
        if sorted(per_topic)[-2] < 3:  # 至少 2 个限流选题里各出现 ≥3 次，过滤偶然口头语
            continue
        lift = round((n / len(thr) + 0.05) / (okr + 0.05), 2)
        cands.append({"gram": g, "throttled_topics": n, "ok_cases": ok_df[g], "ok_rate": round(okr, 3),
                      "throttled_count": sum(per_topic), "lift": lift,
                      "score": round(lift * math.log1p(sum(per_topic)), 1), "covered_by_rule": bool(covered.search(g))})
    # 去掉被更长候选完全包含的短 gram
    cands.sort(key=lambda x: (-x["score"], -len(x["gram"]), x["gram"]))
    kept = []
    for c in cands:
        if not any(c["gram"] in k["gram"] and k["ok_cases"] == c["ok_cases"] for k in kept):
            kept.append(c)
    kept = kept[:top]
    pairs = []
    for x, y in itertools.combinations([k["gram"] for k in kept[:15]], 2):
        if x in y or y in x:
            continue
        tt = sum(1 for g in topic_grams.values() if x in g and y in g)
        oo = sum(1 for i in ok_ids if x in docs[i] and y in docs[i])
        if tt >= 2 and oo <= 1:
            pairs.append({"pair": [x, y], "throttled_topics": tt, "ok_cases": oo})
    return {"warning": MINE_WARNING, "n_throttled_topics": len(thr), "n_ok": len(ok_ids), "candidates": kept, "cooccur": pairs[:15]}


def fmt_pct(value):
    return "—" if value is None else f"{value:.1%}"


def table(metrics, suggestions):
    lines = ["| 规则 | 通道 | 暂定 provisional | 独立题 | 对照命中 · 95%上界 | 异常命中 · 95%上界 | lift | 留一题有效数 · 方向 | 版本配对可比数 | 建议 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for rid, m in metrics.items():
        loo = m["leave_one_topic_out"]
        stable = {None: "不可估", False: "不稳", True: "稳定"}[loo["direction_stable"]]
        paired = sum(p["first_hit"] is not None and p["version_hit"] is not None for p in m["paired_versions"])
        lines.append(f"| {rid} | {'+'.join(m['channels'])} | {m['provisional']} | {m['independent_topics']} | "
                     f"{m['ok_hits']}/{m['n_ok']} · {fmt_pct(m['ok_upper_95'])} | "
                     f"{m['throttled_topic_hits']}/{m['n_throttled_topics']} · {fmt_pct(m['throttled_upper_95'])} | "
                     f"{m['lift'] if m['lift'] is not None else '—'} | {loo['valid']}/{loo['total']} · {stable} | "
                     f"{paired}/{len(m['paired_versions'])} | {suggestions[rid]} |")
    return lines


def cmd_recalibrate(a) -> int:
    rules = core.load_rules(a.rules, a.profile_data)
    if a.min_throttled_topics is not None:
        if a.min_throttled_topics < 1:
            raise ValueError("最少独立异常题数必须为正数")
        rules["lifecycle"] = dict(rules["lifecycle"], min_throttled_topics=a.min_throttled_topics)
    minimum = rules["lifecycle"].get("min_throttled_topics", 3)
    cases = [c for c in core.load_cases(a.cases) if c.get("platform") == a.platform]
    corpus_dir = Path(a.cases).parent / "corpus"
    docs = {c["id"]: core.load_case_doc(c, corpus_dir) for c in cases}
    def analysis(sensitivity):
        first, pairs = core.independent(cases, a.platform, sensitivity=sensitivity)
        metrics = rule_metrics(rules, cases, corpus_dir, a.platform, sensitivity=sensitivity, docs=docs)
        suggestions = {r["id"]: ("仅观察 / 保持" if sensitivity else suggest(r, metrics[r["id"]], rules["lifecycle"]))
                       for r in rules["rules"]}
        baseline = core.compute_baseline(cases, rules["families"], a.platform, sensitivity=sensitivity, docs=docs)
        return {"independent_topics": len(first), "n_ok": sum(core.outcome(c) == "ok" for c in first),
                "n_throttled_topics": sum(core.outcome(c) == "bad" for c in first),
                "paired_versions": len(pairs), "baseline": baseline, "rules": metrics, "suggestions": suggestions}
    main = analysis(False)
    sensitivity = analysis(True)
    mined = mine(cases, corpus_dir, rules, platform=a.platform)
    report = {"schema_version": core.SCHEMA_VERSION, "generated_at": core.now_iso(),
              "rules_version": rules["rules_version"], "platform": a.platform, "min_throttled_topics": minimum,
              "case_counts": dict(Counter(c.get("status") for c in cases)),
              "distribution_counts": dict(Counter((c.get("distribution_axis") or {}).get("status", "unknown") for c in cases)),
              "verified_receipts": sum(map(core.verified, cases)), **main, "sensitivity": sensitivity, "mined": mined}
    if a.apply_metrics:
        # 统计只写用户数据目录的 state.json，规则包永不改写。
        state = core.load_state(a.state_path)
        state.setdefault("metrics_by_platform", {})[a.platform] = {
            rid: {k: v for k, v in m.items() if k not in ("additional_channels", "paired_versions")}
            for rid, m in main["rules"].items()}
        state.setdefault("baseline_by_platform", {})[a.platform] = main["baseline"]
        state.setdefault("changelog", []).append({"at": core.now_iso(), "rules_version": rules["rules_version"],
                                                  "by": "recalibrate", "change": f"{a.platform} 已核主表统计与基线"})
        core.atomic_write_json(a.state_path, state)
    ops = main["baseline"].get("ops", {})
    breakdown = "、".join(f"{key} {count}" for key, count in report["distribution_counts"].items()) or "暂无"
    md = [f"# {a.platform} 规则校准 · {report['generated_at']}", "",
          f"规则 {report['rules_version']}，{len(cases)} 条记录，已核回执 {report['verified_receipts']} 条，分发 {breakdown}。",
          f"主表按每题首个已核版本计票，对照 {main['n_ok']} 题，独立限流选题 {main['n_throttled_topics']} 题。异常不足 {minimum} 题或任一分母为空时冻结建议。",
          "分发明确正常可作对照，旧正常/爆款仅作代理对照。创作者观察可记为异常线索，低播和审核状态不代替分发。缺通道不计未命中，派生版单列。",
          "两组均给出双侧 95% Clopper–Pearson 上界。留一题在固定命中矩阵上比较平滑 lift 方向，缺组不可估。选择偏差仍在，命中率不能解释为处罚概率。",
          f"运营词族每分钟对照中位数 {ops.get('ok_median')}，P90 为 {ops.get('ok_p90')}。", "", *table(main["rules"], main["suggestions"]),
          "", "## 含未核回执的敏感性对照", "",
          f"对照 {sensitivity['n_ok']} 题，异常 {sensitivity['n_throttled_topics']} 题，派生事件 {sensitivity['paired_versions']} 条。仅用于比较，禁止写回。",
          *table(sensitivity["rules"], dict.fromkeys(sensitivity["rules"], "仅观察 / 保持")), "",
          "## 候选词", "", MINE_WARNING, "",
          "候选 " + ("、".join(x["gram"] for x in mined["candidates"]) or "无") + "。",
          "组合 " + ("、".join(" + ".join(x["pair"]) for x in mined["cooccur"]) or "无") + "。",
          "各通道分表、留一题范围和派生命中明细见同目录 latest.json。"]
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir/"latest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    (out_dir/"latest.md").write_text("\n".join(md)+"\n", encoding="utf-8")
    print("\n".join(md))
    print(f"报告 {out_dir/'latest.md'}，未变更任何规则层级。")
    if a.apply_transitions:
        print("自动跃迁已冻结，--apply-transitions 仅显示上述建议。")
    return 0

LAYERS = ("hard_block", "high_risk_empirical", "context_warn", "hypothesis", "falsified_whitelist")
_PRIVATE = [(re.compile(r"(?:/(?:Users|home|Volumes|mnt)/|[A-Za-z]:\\|~/)"), "本机路径"),
            (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "邮箱"),
            (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "手机号"),
            (re.compile(r"https?://"), "链接"),
            (re.compile(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?![\d])|(?<![\d.])\d{4,}(?![\d.])"), "具体播放/粉丝等数字")]


def _literal(pattern: str) -> str:
    return core.compact(re.sub(r"\\.|[\[\](){}?*+|^$.]", "", pattern))


def privacy_problems(proposal: dict, cases: list[dict], corpus_dir, profile: dict) -> list[str]:
    """脱敏检查：不得含标题、字幕原句、笔记 ID、账号、私人路径、自家品牌/域名和具体数字。"""
    problems = []
    texts = {"title": proposal["title"], "observation": proposal["observation"],
             **{f"counterexample[{i}]": t for i, t in enumerate(proposal["counterexamples"])},
             **{f"pattern[{i}]": t for i, t in enumerate(proposal["patterns"])}}
    secrets = []
    for c in cases:
        secrets += [("标题", c.get("title")), ("笔记 ID", c.get("note_id")), ("事件 ID", c.get("id")),
                    ("账号", c.get("account") if c.get("account") not in (None, "default") else None)]
    secrets = [(k, core.compact(v)) for k, v in secrets if v and len(core.compact(v)) >= 4]
    brand_rx = [re.compile(x, re.I) for x in (profile.get("own_brands") or []) + (profile.get("own_domains") or [])]
    corpus = []
    for c in cases:
        if c.get("corpus_ref"):
            try:
                corpus.append(core.compact(core.load_case_doc(c, corpus_dir).sub_text()))
            except OSError:
                pass
    corpus_text = "\n".join(corpus)
    for field, raw in texts.items():
        flat = _literal(raw) if field.startswith("pattern") else core.compact(raw)
        for rx, label in _PRIVATE:
            if rx.search(raw):
                problems.append(f"{field} 含{label}")
        for label, val in secrets:
            if val in flat or (len(flat) >= 6 and flat in val):
                problems.append(f"{field} 含案例{label}")
                break
        if any(rx.search(raw) or rx.search(flat) for rx in brand_rx):
            problems.append(f"{field} 含 profile 中的自家品牌或域名")
        window = 12
        if corpus_text and len(flat) >= window and any(flat[i:i + window] in corpus_text for i in range(len(flat) - window + 1)):
            problems.append(f"{field} 与你的字幕原句连续重合 ≥{window} 字，请改写成概括描述")
        if field.startswith("pattern") and len(_literal(raw)) > 16:
            problems.append(f"{field} 字面过长（>16 字），像是整句照搬，请抽象成触发结构")
    return sorted(set(problems))


def cmd_propose(a) -> int:
    rules = core.load_rules(a.rules)
    known = {r["id"] for r in rules["rules"]} | set(rules.get("legacy_alias", {}))
    if a.rule_id in known:
        raise ValueError(f"规则 ID 已存在：{a.rule_id}，如是修改现有规则请在 observation 中说明")
    if not re.fullmatch(r"(HB|HR|CW|HY|WL)-[A-Z0-9-]{3,48}", a.rule_id):
        raise ValueError("规则 ID 格式应为 HB/HR/CW/HY/WL- 加大写字母、数字和连字符")
    for pat in a.pattern:
        re.compile(pat)
    proposal = {"proposal_schema": 1, "rule_id": a.rule_id, "title": a.title, "layer": a.layer,
                "platforms": a.platforms.split(","), "scope": a.scope.split(","), "detector": "regex",
                "patterns": a.pattern, "observation": a.observation, "counterexamples": a.counterexample or [],
                "evidence": {"independent_throttled_topics": a.throttled_topics, "independent_ok_topics": a.ok_topics,
                             "ok_topics_hit": a.ok_hits, "provenance": "author_observation",
                             "confidence_cap_pct": 50 if a.throttled_topics < 3 else 70},
                "engine_rules_version": rules.get("rules_version")}
    bad = [p for p in proposal["platforms"] if p not in core.PLATFORMS + ["all"]]
    bad += [x for x in proposal["scope"] if x not in ("title", "desc", "subtitle", "ocr", "cover")]
    if bad:
        raise ValueError("未知平台或通道：" + "、".join(bad))
    cases = core.load_cases(a.cases)
    problems = privacy_problems(proposal, cases, Path(a.cases).parent / "corpus", a.profile_data)
    proposal["privacy_check"] = {"passed": not problems, "checks": [
        "不含案例标题、事件 ID、笔记 ID、账号名", "不含本机路径、链接、邮箱、手机号与具体播放数字",
        "不含 profile 中的自家品牌与域名", "与个人字幕原句无 ≥12 字连续重合", "触发模式字面不超过 16 字"]}
    if problems:
        print("脱敏检查未通过，未生成提案：", file=sys.stderr)
        for x in problems:
            print(f"- {x}", file=sys.stderr)
        return 2
    out = Path(a.out_dir or Path(a.cases).parent / "proposals")
    if out.resolve() == core.SKILL_DIR or core.SKILL_DIR in out.resolve().parents:
        raise ValueError("提案不能写进引擎目录")
    out.mkdir(parents=True, exist_ok=True)
    core.atomic_write_json(out / f"{a.rule_id}.json", proposal)
    md = [f"# 规则提案：{a.rule_id} {a.title}", "",
          f"- 层级 `{a.layer}`，平台 {a.platforms}，通道 {a.scope}",
          "- 触发模式：" + "；".join(f"`{x}`" for x in a.pattern),
          f"- 观察依据：{a.observation}",
          f"- 证据：独立异常选题 {a.throttled_topics} 个，对照选题 {a.ok_topics} 个，其中命中 {a.ok_hits} 个；"
          f"单账号观察，置信度上限 {proposal['evidence']['confidence_cap_pct']}%",
          *(f"- 反例：{x}" for x in proposal["counterexamples"]), "",
          "脱敏检查已通过。本文件只在本地生成，未上传。请先通读确认没有可识别你身份或未发布内容的信息，再决定是否提交 PR。"]
    (out / f"{a.rule_id}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"已生成本地提案 {out / (a.rule_id + '.md')}（脱敏检查通过，未上传）")
    return 0



def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="xhs-check 发后回灌与校准")
    p.add_argument("--rules", default=str(core.RULES_PATH))
    p.add_argument("--data-dir", help="个人数据目录；默认 XHS_CHECK_HOME 或 ~/.xhs-check")
    p.add_argument("--profile", help="覆盖 profile.json 路径")
    p.add_argument("--cases", help="覆盖案例库路径（默认 <data-dir>/cases.jsonl）")
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("add")
    s.add_argument("--id", "--event-id", dest="id", required=True)
    for name in ("title", "desc", "tags", "srt", "ocr-json", "published-at", "topic", "derived-from",
                 "note", "note-id", "account", "asset-id", "audit-status", "review-notice", "visibility", "outcome-at"):
        s.add_argument("--" + name)
    cover = s.add_mutually_exclusive_group()
    cover.add_argument("--cover")
    cover.add_argument("--cover-json")
    s.add_argument("--platform", choices=core.PLATFORMS)
    s.add_argument("--status", choices=STATUSES)
    s.add_argument("--distribution", choices=DISTRIBUTIONS)
    s.add_argument("--publish-method", choices=["auto", "manual"])
    s.add_argument("--content-type", choices=CONTENT_TYPES, help="题材人工标注，只记录不打分")
    s.add_argument("--preflight-json", help="preflight --format json 输出，写入 features.visual_motion/source_overlap")
    s.add_argument("--traffic-sources", help="观看来源 recommend=0.6,search=0.1,following=0.2,profile=0.05,nearby=0,other=0.05")
    s.add_argument("--snapshot", action="append", help='多时点快照 JSON，如 {"at":"2026-12-13T18:31+08:00","views":228}，按 at 去重')
    s.add_argument("--retention-curve", help="0–7 秒留存 0=1,1=0.8,…（秒=比例）")
    s.add_argument("--retention-peer-5s", help="同类作品 5 秒留存对照")
    s.add_argument("--op-type", choices=OP_TYPES, help="发后操作日志类型")
    for name in ("op-at", "op-from", "op-to", "op-detail", "op-evidence"):
        s.add_argument("--" + name)
    for key in DISTRIBUTION + CONTENT + ("receipt_verified",):
        arg = "--" + key.replace("_", "-")
        if key in ("creator_observed_throttled", "receipt_verified"):
            s.add_argument(arg, action=argparse.BooleanOptionalAction, default=None)
        elif key == "impressions_total":
            s.add_argument(arg, "--impressions", dest=key)
        else:
            s.add_argument(arg)
    s = sp.add_parser("import-snapshot")
    s.add_argument("--file", required=True)
    s.add_argument("--account", default="default")
    s.add_argument("--platform", default="xhs", choices=core.PLATFORMS)
    s.add_argument("--min-title-ratio", type=float, default=0.85)
    s.add_argument("--dry-run", action="store_true")
    s = sp.add_parser("recalibrate")
    s.add_argument("--platform", default="xhs", choices=core.PLATFORMS)
    s.add_argument("--min-throttled-topics", type=int)
    s.add_argument("--out-dir", help="校准报告目录（默认 <data-dir>/calibration）")
    s.add_argument("--apply-metrics", action="store_true")
    s.add_argument("--apply-transitions", action="store_true", help="兼容旧命令，仅显示建议，自动跃迁冻结")
    s = sp.add_parser("propose-rule", help="生成脱敏规则提案（本地文件）")
    s.add_argument("--rule-id", required=True)
    s.add_argument("--title", required=True)
    s.add_argument("--layer", default="hypothesis", choices=LAYERS)
    s.add_argument("--platforms", required=True, help="逗号分隔，如 xhs,douyin")
    s.add_argument("--scope", required=True, help="逗号分隔：title,desc,subtitle,ocr,cover")
    s.add_argument("--pattern", action="append", required=True, help="抽象后的触发正则，可重复")
    s.add_argument("--observation", required=True, help="概括描述观察依据，不贴原句")
    s.add_argument("--counterexample", action="append", help="概括描述的反例")
    s.add_argument("--throttled-topics", type=int, required=True)
    s.add_argument("--ok-topics", type=int, required=True)
    s.add_argument("--ok-hits", type=int, default=0)
    s.add_argument("--out-dir", help="默认 <data-dir>/proposals")
    a = p.parse_args(argv)
    global STATUS_THRESHOLDS
    try:
        dd = core.DataDir(a.data_dir or (Path(a.cases).parent if a.cases else None))
        a.profile_data = core.load_profile(a.profile or dd.profile)
        STATUS_THRESHOLDS = a.profile_data.get("status_thresholds") or {}
        a.cases = a.cases or str(dd.cases)
        cp = Path(a.cases).resolve()
        if core.SKILL_DIR in cp.parents:
            raise ValueError("案例库不能放在引擎目录内")
        a.state_path = dd.state
        if a.cmd in ("recalibrate", "propose-rule"):
            a.out_dir = a.out_dir or str(Path(a.state_path).parent if a.cmd == "recalibrate" else Path(a.cases).parent / "proposals")
            out = Path(a.out_dir).resolve()
            if out == core.SKILL_DIR or core.SKILL_DIR in out.parents:
                raise ValueError("校准报告不能写进引擎目录")
        Path(a.cases).parent.mkdir(parents=True, exist_ok=True)
        return {"add": cmd_add, "import-snapshot": cmd_import, "recalibrate": cmd_recalibrate,
                "propose-rule": cmd_propose}[a.cmd](a)
    except (ValueError, OSError, KeyError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
