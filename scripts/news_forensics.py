#!/usr/bin/env python3
"""Deep L3 + L4 forensics for news-skill.

L3 (0 extra MCP calls):
  - Negative news event clustering & reprint amplification factor
  - Monthly sentiment volatility & crisis spike inflection detection
  - Sensitive topic taxonomy (司法/质量/环保/人事/融资/经营纠纷)

L4 (optional cross-MCP probe via news_cross_probe.py):
  - Corroborate negative media headlines against enterprise-risk MCP judicial/regulatory records
    (舆论噪音 vs 司法/监管实锤).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Mapping, Optional, Sequence


_TOPIC_RULES: Sequence[tuple[str, Sequence[str]]] = (
    ("司法诉讼与执行", ("诉讼", "起诉", "被告", "被执行", "失信", "限高", "冻结", "仲裁", "侵权", "法院", "判赔", "违法")),
    ("质量安全与召回", ("质量", "召回", "抽检", "不合格", "故障", "事故", "缺陷", "安全隐患", "投诉", "维权")),
    ("环保合规与处罚", ("处罚", "罚款", "环保", "排污", "违规", "监管", "通报", "整改", "警示函", "约谈", "税务")),
    ("人事与高管变动", ("裁员", "欠薪", "离职", "高管", "董事", "实控人", "董事长", "罢免", "内斗", "调查", "失联")),
    ("融资债务与资金链", ("违约", "债务", "逾期", "资金链", "亏损", "业绩下滑", "暴雷", "退市", "质押", "破产", "融资")),
    ("经营合作与市场竞争", ("合作", "签约", "发布", "新品", "获奖", "中标", "扩张", "订单", "上市", "研发")),
)


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    t = " ".join(str(v).split())
    return t or default


def _num(v: Any) -> int:
    if v is None or isinstance(v, bool):
        return 0
    m = re.search(r"-?\d+", str(v).replace(",", ""))
    return int(m.group(0)) if m else 0


def _classify_topic(text: str) -> str:
    for topic, kws in _TOPIC_RULES:
        if any(kw in text for kw in kws):
            return topic
    return "常规企业资讯"


def _norm_title(title: str) -> str:
    s = str(title or "").strip().replace("（", "(").replace("）", ")")
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"[。！？!?,，、；;：:\s]+$", "", s).strip().casefold()


def _build_dry_run_risk_probe(enterprise: str) -> Dict[str, Any]:
    return {
        "enterprise": enterprise,
        "probed": True,
        "risk_score": "82",
        "risk_level": "中低风险（样例）",
        "judicial": {"enforcement": 0, "dishonest": 0, "limited": 0, "hearings": 2, "judgements": 4},
        "penalties_count": 1,
        "penalties_samples": [
            {"date": "2025-11-12", "authority": "市市场监督管理局", "content": "广告宣传用语不规范行政处罚（样例）"}
        ],
        "anomalies_count": 0,
        "anomalies_samples": [],
        "errors": [],
    }


def _build_corroboration(
    probe: Mapping[str, Any],
    neg_count: int,
    topic_neg_counts: Mapping[str, int],
) -> Dict[str, Any]:
    jud = probe.get("judicial") or {}
    sx = int(jud.get("dishonest") or 0)
    xg = int(jud.get("limited") or 0)
    ex = int(jud.get("enforcement") or 0)
    kt = int(jud.get("hearings") or 0)
    ws = int(jud.get("judgements") or 0)
    pen = int(probe.get("penalties_count") or 0)
    anom = int(probe.get("anomalies_count") or 0)

    hard_hits: List[str] = []
    if sx:
        hard_hits.append(f"失信被执行人 {sx} 条")
    if xg:
        hard_hits.append(f"限制高消费 {xg} 条")
    if ex:
        hard_hits.append(f"被执行人 {ex} 条")
    if pen:
        hard_hits.append(f"行政处罚 {pen} 条")
    if anom:
        hard_hits.append(f"经营异常 {anom} 条")
    if kt or ws:
        hard_hits.append(f"开庭 {kt} / 裁判文书 {ws} 条")

    if sx or xg or ex or pen or anom:
        if neg_count > 0:
            verdict = "司法/监管实锤共振"
            note = f"负面舆情与跨风控 MCP 检出的硬性风险记录（{'、'.join(hard_hits)}）存在交集，建议法务与公关联动核验具体案号与整改状态。"
        else:
            verdict = "静默风险（舆情低但风控有实锤）"
            note = f"当前媒体负面样本较少，但风控侧已检出 {'、'.join(hard_hits)}，存在潜在舆情发酵隐患。"
    elif kt or ws:
        verdict = "涉诉线索待核验"
        note = f"风控侧检出普通诉讼程序记录（开庭 {kt} / 裁判文书 {ws}），暂未见失信/限高/行政处罚红线。"
    elif neg_count > 0:
        verdict = "偏舆论噪音（暂未检出司法/行政实锤）"
        note = "存在负面报道样本，但跨风控 MCP 暂未检出被执行、失信、限高、行政处罚或经营异常记录；需人工核对原文判断是否为市场争议或自媒体放大。"
    else:
        verdict = "舆情与风控均未见红线"
        note = "当前样本内负面舆情与跨风控 MCP 均未检出重大司法或监管异常线索。"

    matrix = [
        {"dimension": "上游风控评分 / 等级", "risk_fact": f"{probe.get('risk_score', '-')} / {probe.get('risk_level', '-')}", "news_cross_check": f"负面样本 {neg_count} 篇（单列未平滑）"},
        {"dimension": "执行红线（失信/限高/被执行）", "risk_fact": f"失信 {sx} / 限高 {xg} / 被执行 {ex}", "news_cross_check": f"司法类负面议题 {topic_neg_counts.get('司法诉讼与执行', 0)} 篇"},
        {"dimension": "诉讼活跃度（开庭/文书）", "risk_fact": f"开庭 {kt} / 裁判文书 {ws}", "news_cross_check": "需逐案核对原被告角色，不凭媒体标题定责"},
        {"dimension": "行政处罚与经营异常", "risk_fact": f"行政处罚 {pen} 条 / 经营异常 {anom} 条", "news_cross_check": f"合规/质量类负面议题 {topic_neg_counts.get('环保合规与处罚', 0) + topic_neg_counts.get('质量安全与召回', 0)} 篇"},
    ]
    return {
        "verdict": verdict,
        "summary": note,
        "hard_hits": hard_hits,
        "matrix": matrix,
        "probe": dict(probe),
    }


def build_news_forensics(
    report: Mapping[str, Any],
    *,
    hygiene: Optional[Mapping[str, Any]] = None,
    probe_result: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    deep_probe_enabled: bool = True,
) -> Dict[str, Any]:
    """Compute L3 negative clustering/amplification/volatility/taxonomy + L4 risk corroboration."""
    subj = report.get("subject") or {}
    core = report.get("core_analysis") or {}
    ds = report.get("data_source") or {}
    enterprise = _s(subj.get("enterprise") or subj.get("match_raw"), "目标企业")
    reprint_map = (hygiene or ds.get("data_hygiene") or {}).get("reprint_map") or {}

    news_rows = [dict(r) for r in (core.get("news_list") or []) if isinstance(r, Mapping)]
    trend_raw = [dict(r) for r in (core.get("sentiment_trend") or []) if isinstance(r, Mapping)]

    # 1. Topic taxonomy & Negative clustering + reprint amplification factor
    topic_total: Counter = Counter()
    topic_neg: Counter = Counter()
    neg_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    neg_raw_mentions = 0
    neg_unique_titles = 0

    for row in news_rows:
        title = _s(row.get("标题") or row.get("newsTitle") or row.get("title"), "")
        summary = _s(row.get("简介") or row.get("摘要") or row.get("newsSummary"), "")
        sent = _s(row.get("情感") or row.get("情感标签"), "")
        is_neg = any(k in sent for k in ("负", "消极", "negative"))
        topic = _classify_topic(f"{title} {summary}")
        topic_total[topic] += 1

        rm = reprint_map.get(_norm_title(title)) or {}
        rc = int(rm.get("reprint_count") or row.get("_reprint_count") or 1)
        srcs = list(rm.get("sources") or row.get("_reprint_sources") or [])
        if not srcs and row.get("来源"):
            srcs = [_s(row.get("来源"))]

        if is_neg:
            topic_neg[topic] += 1
            neg_unique_titles += 1
            neg_raw_mentions += rc
            neg_groups[topic].append({
                "title": title or "-",
                "pub_time": _s(row.get("发布时间") or row.get("日期")),
                "reprint_count": rc,
                "sources": "、".join(srcs[:5]) or _s(row.get("来源")),
                "topic": topic,
            })

    reprint_amp = round(neg_raw_mentions / neg_unique_titles, 2) if neg_unique_titles > 0 else 1.0
    negative_clusters: List[Dict[str, Any]] = []
    for topic, items in sorted(neg_groups.items(), key=lambda kv: -sum(i["reprint_count"] for i in kv[1])):
        items_sorted = sorted(items, key=lambda x: (-x["reprint_count"], x["pub_time"]))
        tot_mentions = sum(i["reprint_count"] for i in items_sorted)
        negative_clusters.append({
            "topic": topic,
            "unique_articles": len(items_sorted),
            "total_mentions": tot_mentions,
            "amplification_factor": round(tot_mentions / max(1, len(items_sorted)), 2),
            "lead_headline": items_sorted[0]["title"],
            "lead_sources": items_sorted[0]["sources"],
            "latest_date": max((i["pub_time"] for i in items_sorted if i["pub_time"] != "-"), default="-"),
        })

    topic_taxonomy = [
        {
            "topic": tp,
            "total_count": cnt,
            "negative_count": topic_neg.get(tp, 0),
            "neg_ratio_display": f"约 {round(topic_neg.get(tp, 0) / cnt * 100, 1)}%" if cnt else "-",
        }
        for tp, cnt in topic_total.most_common()
    ]

    # 2. Monthly sentiment volatility & crisis spike inflection detection
    monthly = sorted(
        [
            {
                "period": _s(t.get("周期/月份") or t.get("月份")),
                "neg": _num(t.get("负面") or t.get("消极")),
                "pos": _num(t.get("正面") or t.get("积极")),
            }
            for t in trend_raw
            if _s(t.get("周期/月份") or t.get("月份"), "") not in ("", "-")
        ],
        key=lambda x: x["period"],
    )
    neg_series = [m["neg"] for m in monthly]
    avg_neg = (sum(neg_series) / len(neg_series)) if neg_series else 0.0
    std_neg = math.sqrt(sum((x - avg_neg) ** 2 for x in neg_series) / len(neg_series)) if len(neg_series) >= 2 else 0.0
    spike_threshold = max(3.0, avg_neg + 1.2 * std_neg, avg_neg * 1.8)

    spikes: List[Dict[str, Any]] = []
    for idx, m in enumerate(monthly):
        prev_neg = monthly[idx - 1]["neg"] if idx > 0 else 0
        tot_m = m["neg"] + m["pos"]
        neg_share = round(m["neg"] / tot_m * 100, 1) if tot_m > 0 else 0.0
        if m["neg"] >= spike_threshold or (m["neg"] >= 3 and prev_neg > 0 and m["neg"] >= prev_neg * 2):
            spikes.append({
                "period": m["period"],
                "neg": m["neg"],
                "pos": m["pos"],
                "prev_neg": prev_neg,
                "neg_share_pct": neg_share,
                "signal": "危机拐点尖峰" if m["neg"] >= spike_threshold else "环比翻倍预警",
            })

    volatility = {
        "months_observed": len(monthly),
        "avg_monthly_neg": round(avg_neg, 2),
        "std_monthly_neg": round(std_neg, 2),
        "max_monthly_neg": max(neg_series, default=0),
        "spike_months": spikes,
        "status": f"识别 {len(spikes)} 个负面尖峰拐点" if spikes else "月度负面波动平稳",
    }

    # 3. L4 Cross-MCP judicial/regulatory corroboration
    if not deep_probe_enabled:
        corroboration: Dict[str, Any] = {}
    elif probe_result is not None:
        corroboration = _build_corroboration(probe_result, neg_unique_titles, topic_neg) if probe_result.get("probed") else {"verdict": "风控MCP未返回", "summary": "跨风控 MCP 暂不可用，请检查连接后重试。", "hard_hits": [], "matrix": [], "probe": dict(probe_result)}
    elif dry_run:
        corroboration = _build_corroboration(_build_dry_run_risk_probe(enterprise), neg_unique_titles, topic_neg)
    else:
        corroboration = {}

    return {
        "deep_probe_enabled": bool(deep_probe_enabled),
        "negative_clusters": negative_clusters,
        "reprint_amplification": reprint_amp,
        "neg_unique_titles": neg_unique_titles,
        "neg_raw_mentions": neg_raw_mentions,
        "topic_taxonomy": topic_taxonomy,
        "volatility": volatility,
        "risk_corroboration": corroboration,
        "summary_kpis": {
            "neg_clusters": len(negative_clusters),
            "reprint_amplification": f"{reprint_amp:.2f}x" if neg_unique_titles else "-",
            "spike_months": len(spikes),
            "top_sensitive_topic": negative_clusters[0]["topic"] if negative_clusters else (topic_taxonomy[0]["topic"] if topic_taxonomy else "-"),
            "corroboration_verdict": corroboration.get("verdict", "-") if deep_probe_enabled else "",
        },
    }
