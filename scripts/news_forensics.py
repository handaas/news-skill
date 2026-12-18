#!/usr/bin/env python3
"""Deep L3 + L4 forensics for news-skill.

L3 (0 extra MCP calls):
  - Negative news event clustering & reprint amplification factor
  - Monthly sentiment volatility & crisis spike inflection detection
  - Sensitive topic taxonomy (司法/质量/环保/人事/融资/经营纠纷)

L4 (optional cross-MCP probe via news_cross_probe.py):
  - Corroborate negative media headlines against enterprise-risk MCP judicial/regulatory records
    (舆论噪音 vs 司法/监管记录).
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
    try:
        from news_cross_probe import build_dry_run_risk_probe
        return build_dry_run_risk_probe(enterprise)
    except Exception:
        return {
            "enterprise": enterprise,
            "probed": True,
            "judicial": {"enforcement": 2, "dishonest": 0, "limited": 0, "hearings": 2, "judgements": 4, "court_announcements": 2},
            "penalties_count": 1,
            "penalties_samples": [
                {"date": "2025-07-01", "authority": "市市场监督管理局", "content": "广告宣传用语不规范行政处罚（样例）", "bucket": "历史>12月"}
            ],
            "anomalies_count": 1,
            "anomalies_samples": [
                {"date": "2024-11-01", "remove_date": "2025-07-01", "authority": "市市场监督管理局", "reason": "登记住所无法联系（样例）", "removed": True, "bucket": "历史已移出"}
            ],
            "risk_dual_track": {},
            "dual_samples": {},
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
    ca = int(jud.get("court_announcements") or 0)
    pen = int(probe.get("penalties_count") or 0)
    anom = int(probe.get("anomalies_count") or 0)

    dual = probe.get("risk_dual_track") if isinstance(probe.get("risk_dual_track"), Mapping) else {}
    dims = dual.get("dimensions") if isinstance(dual.get("dimensions"), Mapping) else {}
    enf_d = dims.get("enforcement") or {}
    jd_d = dims.get("judgments") or {}
    kt_d = dims.get("court_hearings") or {}
    ca_d = dims.get("court_announcements") or {}
    pen_d = dims.get("penalties") or {}
    anom_d = dims.get("anomalies") or {}

    enf_cur = int(enf_d.get("current") or 0)
    enf_hist = int(enf_d.get("historical") or (ex if not enf_d else 0))
    jd_cur = int(jd_d.get("current") or 0)
    kt_cur = int(kt_d.get("current") or 0)
    ca_cur = int(ca_d.get("current") or 0)
    pen_cur = int(pen_d.get("current") or 0)
    pen_hist = int(pen_d.get("historical") or (pen if not pen_d else 0))
    anom_cur = int(anom_d.get("current") or 0)
    anom_active = int(anom_d.get("active_in_list") or 0)
    anom_hist = int(anom_d.get("historical") or (anom if not anom_d else 0))

    cur_redline_hits: List[str] = []
    if sx:
        cur_redline_hits.append(f"当前失信被执行人 {sx} 条")
    if xg:
        cur_redline_hits.append(f"当前限制高消费 {xg} 条")
    if enf_cur:
        cur_redline_hits.append(f"近12月新增被执行 {enf_cur} 条（最新 {enf_d.get('latest_current') or '-'}，累计 {ex} 条）")
    if pen_cur:
        cur_redline_hits.append(f"近12月行政处罚 {pen_cur} 条")
    if anom_cur:
        cur_redline_hits.append(f"当前在列/近12月经营异常 {anom_cur} 条（未移出 {anom_active} 条）")

    cur_lit_hits: List[str] = []
    if kt_cur:
        cur_lit_hits.append(f"近12月/当年案号开庭 {kt_cur} 条（累计 {kt}）")
    if jd_cur:
        cur_lit_hits.append(f"近12月裁判文书 {jd_cur} 份（累计 {ws}）")
    if ca_cur:
        cur_lit_hits.append(f"近12月法院公告 {ca_cur} 条（累计 {ca}）")

    hist_only_hits: List[str] = []
    if enf_hist and not enf_cur:
        hist_only_hits.append(f"12个月前历史被执行 {enf_hist} 条（历史最新 {enf_d.get('latest_historical') or '-'}）")
    if pen_hist and not pen_cur:
        hist_only_hits.append(f"12个月前历史行政处罚 {pen_hist} 条（历史最新 {pen_d.get('latest_historical') or '-'}）")
    if anom_hist and not anom_cur:
        hist_only_hits.append(f"历史已移出经营异常 {anom_hist} 条")

    hard_hits = cur_redline_hits + cur_lit_hits + hist_only_hits

    if cur_redline_hits:
        if neg_count > 0:
            verdict = "有负面报道，也查到当前或近期司法与监管记录"
            note = (
                f"报道样本中有 {neg_count} 篇独立负面报道。该企业另有当前或近期公开记录（{'、'.join(cur_redline_hits)}）。"
                "是否涉及同一事项，需核对案号或文书编号、当事方及日期。"
            )
        else:
            verdict = "未检出独立负面报道，但查到当前或近期公开记录"
            note = f"本次样本未见独立负面报道。该企业另有当前或近期公开记录（{'、'.join(cur_redline_hits)}）。"
    elif cur_lit_hits:
        hist_suffix = f"；历史层面存在 {'、'.join(hist_only_hits)}，但近12个月无新增执行或处罚记录" if hist_only_hits else "，失信/限高/近12月被执行/行政处罚/经营异常均为 0"
        verdict = "近12个月查到一般涉诉记录"
        note = f"公开司法侧存在近12月常规涉诉动态（{'、'.join(cur_lit_hits)}）{hist_suffix}；需结合原被告角色与具体案由核验，不宜直接等同于违约失信。"
    elif hist_only_hits or (kt or ws or ca):
        verdict = "本次只查到历史记录"
        note = (
            f"本次仅查到历史司法或监管记录（{'、'.join(hist_only_hits) or f'历史涉诉开庭 {kt} / 文书 {ws}'}）；"
            "近期负面报道可能涉及市场波动或历史事项，请核对首发时间与事实状态。"
        )
    elif neg_count > 0:
        verdict = "有负面报道，暂未查到同类公开记录"
        note = "存在负面报道样本，但公开司法与监管维度均未检出被执行、失信、限高、行政处罚或经营异常记录；可核对报道原文及所涉当事方。"
    else:
        verdict = "本次样本未见负面报道或所查异常记录"
        note = "当前样本内负面舆情与司法/监管公开维度均未检出重大异常线索。"

    dual_verdict = str(dual.get("verdict") or verdict)
    dual_cut = str(dual.get("cutoff_date") or "-")
    cur_n = int(dual.get("current_count") or len(cur_redline_hits) + len(cur_lit_hits))
    hist_n = int(dual.get("historical_count") or len(hist_only_hits))

    enf_fact = (
        f"失信 {sx} / 限高 {xg} / 近12月被执行 {enf_cur} 条（历史>12月 {enf_hist} 条；累计总披露 {ex} 条）"
        if ex or sx or xg
        else "失信 0 / 限高 0 / 被执行 0（本次未查到所列记录）"
    )
    lit_fact = f"近12月开庭 {kt_cur}（累计 {kt}）/ 近12月文书 {jd_cur}（累计 {ws}）/ 近12月公告 {ca_cur}（累计 {ca}）"
    reg_fact = (
        f"行政处罚近12月 {pen_cur} 条（历史 {pen_hist} 条，累计 {pen}）/ 经营异常在列 {anom_cur} 条（历史已移出 {anom_hist} 条，累计 {anom}）"
    )

    matrix = [
        {
            "dimension": f"风险时效分层（切分点 {dual_cut}）",
            "risk_fact": f"当前存续/近12月 {cur_n} 项 ｜ 历史已结 {hist_n} 项 ｜ {dual_verdict}",
            "news_cross_check": f"去重后独立负面报道 {neg_count} 篇（负面计数原值单列）",
        },
        {
            "dimension": "司法执行（失信、限高、被执行）",
            "risk_fact": enf_fact,
            "news_cross_check": f"司法诉讼与执行类负面议题 {topic_neg_counts.get('司法诉讼与执行', 0)} 篇",
        },
        {
            "dimension": "涉诉活跃度（开庭/文书/公告）",
            "risk_fact": lit_fact,
            "news_cross_check": "需逐案核对原被告角色（主动维权起诉不等于企业违约）",
        },
        {
            "dimension": "行政监管与经营异常",
            "risk_fact": reg_fact,
            "news_cross_check": f"合规/质量类负面议题 {topic_neg_counts.get('环保合规与处罚', 0) + topic_neg_counts.get('质量安全与召回', 0)} 篇",
        },
    ]
    return {
        "verdict": verdict,
        "summary": note,
        "hard_hits": hard_hits,
        "current_redline_hits": cur_redline_hits,
        "current_litigation_hits": cur_lit_hits,
        "historical_only_hits": hist_only_hits,
        "risk_dual_track": dict(dual),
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
        corroboration = _build_corroboration(probe_result, neg_unique_titles, topic_neg) if probe_result.get("probed") else {"verdict": "暂未返回公开记录", "summary": "司法与监管对照数据暂未返回，建议稍后复核。", "hard_hits": [], "matrix": [], "probe": dict(probe_result)}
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
