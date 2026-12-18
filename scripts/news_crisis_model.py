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

    if neg_n >= 10 or len(negative_rows) >= 3:
        alert_level = "负面报道较多，建议优先复核"
    elif neg_n > 0 or negative_rows:
        alert_level = "已收录负面报道"
    else:
        alert_level = "本次样本未见负面报道"

    disclosures: List[str] = [
        "负面报道数和负面样本数分别按来源统计及样本记录列示。",
        "同题转载按标题归并并保留转载数。核对具体事项时，可查阅首发报道及相关公开记录。",
    ]
    if dry_run or ds.get("dry_run"):
        disclosures.append("当前为样例演练模式，真实公关预警需运行实采模式获取最新公开数据。")

    kpis = [
        {"label": "负面舆情数(重点关注)", "value": str(neg_n), "hint": "严格原值揭示，绝不用正面声量冲抵"},
        {"label": "正面 / 中性 / 未知", "value": f"{pos_n} / {neu_n} / {unk_n}", "hint": f"四类统计合计 {total_n} 条"},
        {"label": "清洗后有效样本", "value": str(len(news_rows)), "hint": f"其中独立负面样本 {len(negative_rows)} 篇"},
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
