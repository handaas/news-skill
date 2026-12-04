#!/usr/bin/env python3
"""Domain data model for news-skill deliverables (Crisis DOCX Brief, Monitor HTML & 3-Sheet Workbook)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping


def _num(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    text = str(val).replace(",", "").strip()
    m = re.search(r"-?\d+", text)
    if not m:
        return 0
    try:
        return int(m.group(0))
    except ValueError:
        return 0


def _text(val: Any, default: str = "-") -> str:
    if val is None:
        return default
    t = " ".join(str(val).split())
    return t if t else default


def build_news_crisis_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Build normalized Sentiment Monitoring & Crisis PR Response model preserving verbatim negative counts."""
    subject = dict(payload.get("subject") or {})
    core = dict(payload.get("core_analysis") or {})
    ds = dict(payload.get("data_source") or {})

    subject_name = _text(subject.get("enterprise") or subject.get("match_raw"), "目标企业")
    stats_kv = dict(core.get("news_statistics") or {}) if isinstance(core.get("news_statistics"), Mapping) else {}
    sent_dist = [dict(r) for r in (core.get("sentiment_dist") or []) if isinstance(r, Mapping)]
    sent_trend = [dict(r) for r in (core.get("sentiment_trend") or []) if isinstance(r, Mapping)]
    related = [dict(r) for r in (core.get("related_enterprises") or []) if isinstance(r, Mapping)]
    sources = [dict(r) for r in (core.get("news_source") or []) if isinstance(r, Mapping)]
    news_raw = [dict(r) for r in (core.get("news_list") or []) if isinstance(r, Mapping)]
    repost = dict(core.get("repost_summary") or {}) if isinstance(core.get("repost_summary"), Mapping) else {}
    metrics = [dict(m) for m in (payload.get("metrics") or []) if isinstance(m, Mapping)]
    insights = [dict(i) for i in (payload.get("insights") or []) if isinstance(i, Mapping)]

    pos_n = _num(stats_kv.get("正面"))
    neg_n = _num(stats_kv.get("负面"))
    neu_n = _num(stats_kv.get("中性"))
    unk_n = _num(stats_kv.get("未知"))
    total_n = pos_n + neg_n + neu_n + unk_n

    news_rows: List[Dict[str, Any]] = []
    negative_rows: List[Dict[str, Any]] = []
    for n in news_raw:
        sent = _text(n.get("情感") or n.get("情感标签"))
        row = {
            "title": _text(n.get("标题")),
            "source": _text(n.get("来源") or n.get("媒体来源")),
            "pub_time": _text(n.get("发布时间") or n.get("日期")),
            "sentiment": sent,
            "url": _text(n.get("链接") or n.get("url")),
            "summary": _text(n.get("简介") or n.get("摘要")),
        }
        news_rows.append(row)
        if any(tok in sent for tok in ("负", "消极", "negative")):
            negative_rows.append(row)

    trend_rows = sorted(
        [
            {
                "period": _text(t.get("周期/月份") or t.get("月份")),
                "neg": _num(t.get("负面") or t.get("消极")),
                "pos": _num(t.get("正面") or t.get("积极")),
            }
            for t in sent_trend
        ],
        key=lambda x: x["period"],
    )

    alert_level = "高度警惕（存在多条负面舆情）" if neg_n >= 10 or len(negative_rows) >= 3 else ("持续跟踪（存在负面记录）" if neg_n > 0 or len(negative_rows) > 0 else "常规观测（统计口径未见负面条数）")

    disclosures: List[str] = [
        "【严禁平滑负面舆情】负面舆情数量与负面样本条数按上游原始情感标签单列揭示，不使用正面数量冲抵或掩盖风险事件。",
        "同题转载未跨媒体合并去重，舆情明细条数不等于独立公关危机事件数量；需人工核对原文链接确认事实与时效。",
    ]
    if dry_run or ds.get("dry_run"):
        disclosures.append("当前为 dry-run 样例模式，真实公关预警需运行非 dry-run 实时拉取。")

    kpis = [
        {"label": "负面舆情数(重点关注)", "value": str(neg_n), "hint": "严格原值揭示，绝不用正面声量冲抵"},
        {"label": "正面 / 中性 / 未知", "value": f"{pos_n} / {neu_n} / {unk_n}", "hint": f"四类统计合计 {total_n} 条"},
        {"label": "当前页舆情样本", "value": str(len(news_rows)), "hint": f"其中负面样本文章 {len(negative_rows)} 条"},
        {"label": "媒体源 / 共现企业", "value": f"{len(sources)} 媒 / {len(related)} 企", "hint": f"预警级别：{alert_level}"},
    ]

    return {
        "subject_name": subject_name,
        "generated_at": _text(ds.get("generated_at")),
        "dry_run": bool(dry_run or ds.get("dry_run")),
        "alert_level": alert_level,
        "kpis": kpis,
        "counts": {"pos": pos_n, "neg": neg_n, "neu": neu_n, "unk": unk_n, "total": total_n},
        "sentiment_dist": [{"category": _text(s.get("类别")), "count": _num(s.get("数量"))} for s in sent_dist],
        "trend_rows": trend_rows,
        "related_enterprises": [{"name": _text(r.get("关联企业")), "count": _num(r.get("共现次数"))} for r in related],
        "news_sources": [{"source": _text(s.get("媒体来源")), "count": _num(s.get("报道数量"))} for s in sources],
        "negative_rows": negative_rows,
        "news_rows": news_rows,
        "repost_summary": repost,
        "metrics": metrics,
        "insights": insights,
        "disclosures": disclosures,
    }
