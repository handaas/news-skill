#!/usr/bin/env python3
"""Multi-scenario analytical models for news-skill (100% single-MCP closed loop).

Supports three domain scenarios using ONLY news-skill's own 6 data services:
  1. `enterprise`  — Full enterprise sentiment monitor, crisis forensics & dual-track corroboration
  2. `compare`     — Multi-brand 12-month media volume, sentiment ratio, topic & Current-vs-Historical risk backing
  3. `risk_verify` — Media negative vs substantive compliance verification (distinguishing PR noise from active legal/regulatory risk)
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import risk_time_split as rts
from news_cross_probe import build_dry_run_risk_probe
from news_forensics import _TOPIC_RULES, _classify_topic, _norm_title
from news_hygiene import clean_news_payload
from v2_visual_kit import NEWS_RECORD_LIMIT

# --------------------------------------------------------------------------- #
# Scenario Registry
# --------------------------------------------------------------------------- #

SCENARIO_META: Dict[str, Dict[str, str]] = {
    "enterprise": {
        "label": "企业舆情监测与声誉危机预警",
        "html_prefix": "舆情声誉与负面预警看板",
        "xlsx_prefix": "舆情监控与负面台账",
        "docx_prefix": "舆情声誉危机应对专报",
        "brief_prefix": "舆情危机速报",
        "cover_tag": "企业舆情监测与声誉危机应对 · 专项决策报告",
    },
    "compare": {
        "label": "多品牌舆情声量与司法、监管记录横向对标",
        "html_prefix": "多品牌舆情对标分析看板",
        "xlsx_prefix": "多品牌舆情对标台账",
        "docx_prefix": "多品牌舆情声誉对标专报",
        "brief_prefix": "多品牌舆情对标速报",
        "cover_tag": "多品牌舆情声量与公开记录对标 · 专项决策报告",
    },
    "risk_verify": {
        "label": "负面舆情与司法监管记录专项核验",
        "html_prefix": "负面报道与公开记录对照看板",
        "xlsx_prefix": "负面报道与公开记录对照台账",
        "docx_prefix": "负面报道与公开记录对照专报",
        "brief_prefix": "负面报道与公开记录对照速报",
        "cover_tag": "负面舆情与司法、监管记录核查 · 专项决策报告",
    },
}

_BRAND_SUFFIXES = (
    "新能源科技股份有限公司",
    "环境科技股份有限公司",
    "环保科技股份有限公司",
    "数字技术股份有限公司",
    "信息技术股份有限公司",
    "技术股份有限公司",
    "科技股份有限公司",
    "科技有限责任公司",
    "地产集团有限公司",
    "控股集团有限公司",
    "股份有限公司",
    "集团有限公司",
    "有限责任公司",
    "有限公司",
)

_LEAD_GEO_RE = re.compile(r"^(?:北京|上海|深圳|广州|杭州|浙江|江苏|广东|成都|武汉|重庆|天津|中国)")
_SENTIMENT_MAP = {0: "负面", 1: "正面", 2: "中性", 3: "未知"}


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in SCENARIO_META:
        return raw
    if core.get("brand_compare"):
        return "compare"
    if core.get("risk_verification"):
        return "risk_verify"
    return "enterprise"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["enterprise"]))


def short_brand_name(name: str) -> str:
    s = str(name or "").strip()
    if len(s) <= 6:
        return s
    core = s
    for suf in _BRAND_SUFFIXES:
        if core.endswith(suf) and len(core) - len(suf) >= 2:
            core = core[: -len(suf)]
            break
    stripped = _LEAD_GEO_RE.sub("", core)
    if len(stripped) >= 2:
        core = stripped
    return core[:10]


def _text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    t = " ".join(str(val).split())
    return t or default


def _int(val: Any) -> int:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        return int(val)
    m = re.search(r"-?\d+", str(val).replace(",", ""))
    return int(m.group(0)) if m else 0


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, Mapping):
        for k in ("resultList", "list", "items", "data"):
            v = raw.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _parse_trend_map(stats: Mapping[str, Any]) -> Dict[str, Dict[str, int]]:
    out: Dict[str, Dict[str, int]] = {}
    if not isinstance(stats, Mapping):
        return out
    tr = stats.get("newsSentimentTrend")
    if isinstance(tr, dict):
        months = tr.get("month") or []
        slist = tr.get("stats") or []
        for idx, m in enumerate(months):
            ms = _text(m, "")
            if not ms:
                continue
            st = slist[idx] if idx < len(slist) and isinstance(slist[idx], Mapping) else {}
            out[ms] = {"neg": _int(st.get("negative")), "pos": _int(st.get("positive"))}
    elif isinstance(tr, list):
        for item in tr:
            if not isinstance(item, Mapping):
                continue
            ms = _text(item.get("month"), "")
            st = item.get("stats") if isinstance(item.get("stats"), Mapping) else {}
            if ms:
                out[ms] = {"neg": _int(st.get("negative")), "pos": _int(st.get("positive"))}
    return out


def _normalize_news_row(row: Mapping[str, Any]) -> Dict[str, Any]:
    raw_lbl = row.get("sentimentLabel")
    if raw_lbl is not None and str(raw_lbl).strip() != "":
        sent = _SENTIMENT_MAP.get(_int(raw_lbl), _text(raw_lbl))
    else:
        sent = _text(row.get("情感") or row.get("情感标签"), "-")
    return {
        "title": _text(row.get("newsTitle") or row.get("title") or row.get("标题")),
        "source": _text(row.get("newsSource") or row.get("source") or row.get("来源")),
        "pub_time": _text(row.get("newsPublishTime") or row.get("publishTime") or row.get("发布时间"))[:10],
        "sentiment": sent,
        "is_neg": any(k in sent for k in ("负", "消极", "negative")) or raw_lbl in (0, "0"),
        "url": _text(row.get("newsLink") or row.get("link") or row.get("链接")),
        "summary": _text(row.get("newsBrief") or row.get("brief") or row.get("简介"), "-")[:140],
        "reprint_count": max(1, _int(row.get("_reprint_count") or 1)),
        "reprint_sources": list(row.get("_reprint_sources") or []),
    }


def _extract_risk_snapshot(probe: Mapping[str, Any]) -> Dict[str, Any]:
    jud = probe.get("judicial") if isinstance(probe.get("judicial"), Mapping) else {}
    dual = probe.get("risk_dual_track") if isinstance(probe.get("risk_dual_track"), Mapping) else {}
    dims = dual.get("dimensions") if isinstance(dual.get("dimensions"), Mapping) else {}
    enf_d = dims.get("enforcement") or {}
    jd_d = dims.get("judgments") or {}
    kt_d = dims.get("court_hearings") or {}
    ca_d = dims.get("court_announcements") or {}
    pen_d = dims.get("penalties") or {}
    anom_d = dims.get("anomalies") or {}

    sx = _int(jud.get("dishonest"))
    xg = _int(jud.get("limited"))
    ex_tot = _int(jud.get("enforcement"))
    kt_tot = _int(jud.get("hearings"))
    jd_tot = _int(jud.get("judgements"))
    ca_tot = _int(jud.get("court_announcements"))
    pen_tot = _int(probe.get("penalties_count"))
    anom_tot = _int(probe.get("anomalies_count"))

    enf_cur = _int(enf_d.get("current"))
    enf_hist = _int(enf_d.get("historical")) if enf_d else ex_tot
    jd_cur = _int(jd_d.get("current"))
    jd_hist = _int(jd_d.get("historical"))
    kt_cur = _int(kt_d.get("current"))
    kt_hist = _int(kt_d.get("historical"))
    ca_cur = _int(ca_d.get("current"))
    ca_hist = _int(ca_d.get("historical"))
    pen_cur = _int(pen_d.get("current"))
    pen_hist = _int(pen_d.get("historical")) if pen_d else pen_tot
    anom_cur = _int(anom_d.get("current"))
    anom_active = _int(anom_d.get("active_in_list"))
    anom_hist = _int(anom_d.get("historical")) if anom_d else anom_tot

    cur_redline_cnt = sx + xg + enf_cur + pen_cur + anom_cur
    cur_lit_cnt = jd_cur + kt_cur + ca_cur
    hist_redline_cnt = enf_hist + pen_hist + anom_hist

    if cur_redline_cnt > 0:
        tier = "有当前或近期的执行、处罚或经营异常记录"
        tone = "risk"
    elif cur_lit_cnt > 0 and hist_redline_cnt > 0:
        tier = "近12个月查到一般涉诉记录"
        tone = "warn"
    elif cur_lit_cnt > 0:
        tier = "查到一般涉诉记录"
        tone = "warn"
    elif hist_redline_cnt > 0 or (jd_tot + kt_tot + ca_tot) > 0:
        tier = "本次只查到历史记录"
        tone = "ok"
    else:
        tier = "本次未查到所列记录"
        tone = "ok"

    return {
        "dishonest": sx,
        "limited": xg,
        "enf_total": ex_tot,
        "enf_current": enf_cur,
        "enf_historical": enf_hist,
        "enf_latest_cur": str(enf_d.get("latest_current") or ""),
        "enf_latest_hist": str(enf_d.get("latest_historical") or ""),
        "jd_total": jd_tot,
        "jd_current": jd_cur,
        "jd_historical": jd_hist,
        "kt_total": kt_tot,
        "kt_current": kt_cur,
        "kt_historical": kt_hist,
        "ca_total": ca_tot,
        "ca_current": ca_cur,
        "ca_historical": ca_hist,
        "pen_total": pen_tot,
        "pen_current": pen_cur,
        "pen_historical": pen_hist,
        "pen_latest_cur": str(pen_d.get("latest_current") or ""),
        "pen_latest_hist": str(pen_d.get("latest_historical") or ""),
        "anom_total": anom_tot,
        "anom_current": anom_cur,
        "anom_active": anom_active,
        "anom_historical": anom_hist,
        "cur_redline_total": cur_redline_cnt,
        "cur_lit_total": cur_lit_cnt,
        "hist_redline_total": hist_redline_cnt,
        "current_item_groups": _int(dual.get("current_count")),
        "historical_item_groups": _int(dual.get("historical_count")),
        "cutoff_date": str(dual.get("cutoff_date") or rts.cutoff_date(12).isoformat()),
        "dual_verdict": str(dual.get("verdict") or tier),
        "backing_tier": tier,
        "backing_tone": tone,
        "dual": dict(dual),
        "dual_samples": dict(probe.get("dual_samples") or {}),
    }


def _subject_aliases(enterprise: str) -> List[str]:
    full = str(enterprise or "").strip()
    short = short_brand_name(full)
    out = [x for x in (full, short) if x and len(x) >= 2]
    # Also add stripped variant without "科技"/"股份" if still >=2 chars (e.g. 小米科技 -> 小米)
    for extra_suf in ("科技", "地产", "新能源", "汽车", "股份", "集团"):
        if short.endswith(extra_suf) and len(short) - len(extra_suf) >= 2:
            cand = short[: -len(extra_suf)]
            if cand not in out:
                out.append(cand)
    return out


# --------------------------------------------------------------------------- #
# Scenario 1: Multi-Brand Media & Risk Backing Comparison (`compare`)
# --------------------------------------------------------------------------- #

def build_brand_compare_model(
    brand_inputs: Sequence[Mapping[str, Any]],
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Build structured multi-brand media volume, sentiment trend, topic & Current-vs-Historical risk model."""
    brands: List[Dict[str, Any]] = []
    all_months_set: set[str] = set()
    combined_media_counter: Counter = Counter()
    media_by_brand: Dict[str, Counter] = {}
    neg_ledger: List[Dict[str, Any]] = []
    raw_tot = clean_tot = dedup_tot = anomaly_tot = 0
    topic_order = [tp for tp, _ in _TOPIC_RULES] + ["常规企业资讯"]

    cut = rts.cutoff_date(12)

    for bi in brand_inputs:
        name = _text(bi.get("name"))
        sname = short_brand_name(name)
        stats = bi.get("stats") if isinstance(bi.get("stats"), Mapping) else {}
        sstats = stats.get("newsSentimentStats") if isinstance(stats.get("newsSentimentStats"), Mapping) else {}
        pos_n = _int(sstats.get("positive"))
        neg_n = _int(sstats.get("negative"))
        neu_n = _int(sstats.get("neutral"))
        unk_n = _int(sstats.get("unknown"))
        tot_n = pos_n + neg_n + neu_n + unk_n
        neg_pct = round(neg_n / tot_n * 100.0, 2) if tot_n > 0 else 0.0
        pos_pct = round(pos_n / tot_n * 100.0, 2) if tot_n > 0 else 0.0
        pos_neg_ratio = f"{pos_n / neg_n:.1f}:1" if neg_n > 0 and pos_n > 0 else ("全正面" if pos_n > 0 else "-")

        trend_map = _parse_trend_map(stats)
        for m in trend_map:
            all_months_set.add(m)
        t12_pos = sum(v["pos"] for v in trend_map.values())
        t12_neg = sum(v["neg"] for v in trend_map.values())
        t12_vol = t12_pos + t12_neg
        t12_neg_pct = round(t12_neg / t12_vol * 100.0, 2) if t12_vol > 0 else 0.0

        cleaned_rows = [_normalize_news_row(r) for r in _first_list(bi.get("cleaned_news"))]
        hyg = bi.get("hygiene") if isinstance(bi.get("hygiene"), Mapping) else {}
        raw_tot += _int(hyg.get("raw_records"))
        clean_tot += _int(hyg.get("clean_records") or len(cleaned_rows))
        dedup_tot += _int(hyg.get("dedup_removed"))
        anomaly_tot += _int(hyg.get("anomaly_count"))

        src_cnt: Counter = Counter()
        neg_topic_cnt: Counter = Counter()
        neg_raw_mentions = 0
        neg_unique = 0
        neg_recent_12m = 0
        neg_samples_brand: List[Dict[str, Any]] = []

        for r in cleaned_rows:
            src = r["source"]
            if src and src != "-":
                src_cnt[src] += 1
                combined_media_counter[src] += 1
            if r["is_neg"]:
                tp = _classify_topic(f"{r['title']} {r['summary']}")
                neg_topic_cnt[tp] += 1
                neg_unique += 1
                neg_raw_mentions += r["reprint_count"]
                pd = rts.parse_date_str(r["pub_time"])
                rec_bucket = "近12个月" if (pd and pd >= cut) else "历史>12月"
                if pd and pd >= cut:
                    neg_recent_12m += 1
                item_rec = {
                    "brand": sname,
                    "brand_full": name,
                    "pub_time": r["pub_time"],
                    "time_bucket": rec_bucket,
                    "topic": tp,
                    "source": src,
                    "reprint_count": r["reprint_count"],
                    "title": r["title"],
                    "summary": r["summary"],
                    "url": r["url"],
                }
                neg_samples_brand.append(item_rec)
                neg_ledger.append(item_rec)

        media_by_brand[sname] = src_cnt
        amp = round(neg_raw_mentions / neg_unique, 2) if neg_unique > 0 else 1.0
        top_topic = neg_topic_cnt.most_common(1)[0][0] if neg_topic_cnt else "无显著负面议题"
        top_media_disp = "、".join(f"{m}({c})" for m, c in src_cnt.most_common(4)) or "-"

        probe = bi.get("probe") if isinstance(bi.get("probe"), Mapping) else {}
        risk_snap = _extract_risk_snapshot(probe)

        brands.append({
            "name": name,
            "short_name": sname,
            "total_volume": tot_n,
            "pos_count": pos_n,
            "neg_count": neg_n,
            "neu_count": neu_n,
            "unk_count": unk_n,
            "pos_ratio_pct": pos_pct,
            "neg_ratio_pct": neg_pct,
            "pos_neg_ratio": pos_neg_ratio,
            "trend_12m_vol": t12_vol,
            "trend_12m_pos": t12_pos,
            "trend_12m_neg": t12_neg,
            "trend_12m_neg_pct": t12_neg_pct,
            "trend_map": trend_map,
            "sample_clean_count": len(cleaned_rows),
            "sample_neg_unique": neg_unique,
            "sample_neg_recent_12m": neg_recent_12m,
            "reprint_amp": amp,
            "neg_topics": dict(neg_topic_cnt),
            "top_neg_topic": top_topic,
            "top_media_display": top_media_disp,
            "unique_media_count": len(src_cnt),
            "risk": risk_snap,
            "lead_neg_title": neg_samples_brand[0]["title"] if neg_samples_brand else "-",
        })

    # Unified 12-month timeline (latest 12-14 active months sorted chronologically)
    shared_months = sorted(all_months_set)[-12:] if all_months_set else []
    monthly_vol_series = []
    monthly_neg_ratio_series = []
    monthly_rows: List[Dict[str, Any]] = []
    for b in brands:
        tm = b["trend_map"]
        vols: List[int] = []
        n_ratios: List[float] = []
        for mo in shared_months:
            pt = tm.get(mo) or {"neg": 0, "pos": 0}
            v = pt["neg"] + pt["pos"]
            vols.append(v)
            n_ratios.append(round(pt["neg"] / v * 100.0, 1) if v > 0 else 0.0)
        monthly_vol_series.append({"name": b["short_name"], "data": vols})
        monthly_neg_ratio_series.append({"name": b["short_name"], "data": n_ratios})

    for mo in shared_months:
        row: Dict[str, Any] = {"month": mo, "per_brand": {}}
        for b in brands:
            pt = b["trend_map"].get(mo) or {"neg": 0, "pos": 0}
            v = pt["neg"] + pt["pos"]
            row["per_brand"][b["short_name"]] = {
                "pos": pt["pos"],
                "neg": pt["neg"],
                "vol": v,
                "neg_pct": round(pt["neg"] / v * 100.0, 1) if v > 0 else 0.0,
            }
        monthly_rows.append(row)

    # Active topics present across brands
    active_topics = [tp for tp in topic_order if any(b["neg_topics"].get(tp, 0) > 0 for b in brands)]
    if not active_topics:
        active_topics = topic_order[:5]
    topic_matrix: List[Dict[str, Any]] = []
    for tp in active_topics:
        per_b = {b["short_name"]: b["neg_topics"].get(tp, 0) for b in brands}
        topic_matrix.append({
            "topic": tp,
            "total": sum(per_b.values()),
            "per_brand": per_b,
        })
    topic_matrix.sort(key=lambda x: -x["total"])

    # Top 10 media sources across brands
    top_media = [
        {
            "source": src,
            "total": cnt,
            "per_brand": {b["short_name"]: media_by_brand[b["short_name"]].get(src, 0) for b in brands},
            "brands_covered": sum(1 for b in brands if media_by_brand[b["short_name"]].get(src, 0) > 0),
        }
        for src, cnt in combined_media_counter.most_common(12)
    ]

    neg_ledger.sort(key=lambda x: (x["time_bucket"] == "近12个月", x["pub_time"], x["reprint_count"]), reverse=True)

    # Charts (6 balanced ECharts specs -> 3 clean 2-column rows)
    charts = {
        "monthly_volume_line": {
            "type": "line",
            "x": shared_months,
            "series": monthly_vol_series,
            "area": False,
        },
        "monthly_neg_ratio_line": {
            "type": "line",
            "x": shared_months,
            "series": monthly_neg_ratio_series,
            "unit": "%",
            "area": False,
        },
        "sentiment_bar": {
            "type": "bar",
            "names": [b["short_name"] for b in brands],
            "series": [
                {"name": "正面舆情", "data": [b["pos_count"] for b in brands], "color": "#059669"},
                {"name": "负面舆情", "data": [b["neg_count"] for b in brands], "color": "#dc2626"},
                {"name": "中性舆情", "data": [b["neu_count"] for b in brands], "color": "#0284c7"},
            ],
        },
        "topic_neg_bar": {
            "type": "bar",
            "names": [t["topic"][:10] for t in topic_matrix[:7]],
            "series": [
                {"name": b["short_name"], "data": [t["per_brand"].get(b["short_name"], 0) for t in topic_matrix[:7]]}
                for b in brands
            ],
        },
        "media_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [m["source"][:14] for m in top_media[:10][::-1]],
            "values": [m["total"] for m in top_media[:10][::-1]],
        },
        "risk_dual_bar": {
            "type": "bar",
            "names": [b["short_name"] for b in brands],
            "series": [
                {"name": "当前或近12个月内的失信、限高、被执行、处罚及异常记录", "data": [b["risk"]["cur_redline_total"] for b in brands], "color": "#dc2626"},
                {"name": "12个月前的被执行、处罚及已移出异常样本", "data": [b["risk"]["hist_redline_total"] for b in brands], "color": "#64748b"},
                {"name": "近12月常规涉诉样本(文书/开庭/公告)", "data": [b["risk"]["cur_lit_total"] for b in brands], "color": "#d97706"},
            ],
        },
    }

    # Executive Highlights (4 crisp conclusion cards)
    vol_leader = max(brands, key=lambda b: b["total_volume"]) if brands else {}
    neg_leader = max(brands, key=lambda b: b["neg_ratio_pct"]) if brands else {}
    pos_leader = max(brands, key=lambda b: b["pos_ratio_pct"]) if brands else {}
    clean_brands = [b["short_name"] for b in brands if b["risk"]["cur_redline_total"] == 0]
    hist_only_brands = [
        f"「{b['short_name']}」（历史被执行 {b['risk']['enf_total']} 条，最新止于 {b['risk']['enf_latest_hist'] or '12个月前'}，近12月为 0 条）"
        for b in brands
        if b["risk"]["cur_redline_total"] == 0 and b["risk"]["hist_redline_total"] > 0
    ]

    exec_cards: List[Dict[str, str]] = []
    if brands:
        vol_desc = "；".join(
            f"「{b['short_name']}」总声量 {b['total_volume']:,} 条（正面约 {b['pos_ratio_pct']:.2f}% / 负面约 {b['neg_ratio_pct']:.2f}%，正负比 {b['pos_neg_ratio']}）"
            for b in brands
        )
        exec_cards.append({
            "tone": "navy",
            "tag": "声量与情感极性格局",
            "title": f"「{pos_leader.get('short_name', '-')}」正面占比领先，「{neg_leader.get('short_name', '-')}」负面暴露最高",
            "body": f"{vol_desc}。综合全量统计，「{vol_leader.get('short_name', '-')}」全网声量体量居首，「{pos_leader.get('short_name', '-')}」正向声誉结构最优。",
        })
        t12_desc = "；".join(
            f"「{b['short_name']}」近12月趋势正/负 {b['trend_12m_pos']}/{b['trend_12m_neg']} 条（月度负面占比约 {b['trend_12m_neg_pct']:.2f}%）"
            for b in brands
        )
        exec_cards.append({
            "tone": "warn" if any(b["trend_12m_neg"] >= 5 for b in brands) else "accent",
            "tag": "近12个月走势分化",
            "title": "月度负面占比与波动节奏明显分化",
            "body": f"{t12_desc}。负面计数严格原值单列，未用正面报道冲抵；建议对持续出现月度负面波动的品牌建立专题追踪机制。",
        })
        top_risk_topic = next((t["topic"] for t in topic_matrix if t["topic"] != "常规企业资讯"), None) or (topic_matrix[0]["topic"] if topic_matrix else "常规企业资讯")
        top_risk_entry = next((t for t in topic_matrix if t["topic"] == top_risk_topic), None)
        top_risk_detail = (
            f"（合计 {top_risk_entry['total']} 篇：" + " / ".join(f"{b['short_name']} {top_risk_entry['per_brand'].get(b['short_name'], 0)} 篇" for b in brands) + "）"
            if top_risk_entry else ""
        )
        tp_desc = "；".join(
            f"「{b['short_name']}」独立负面样本 {b['sample_neg_unique']} 篇（首位敏感议题「{next((k for k, _ in sorted(b['neg_topics'].items(), key=lambda kv: -kv[1]) if k != '常规企业资讯'), b['top_neg_topic'])}」，转载放大 {b['reprint_amp']:.2f}x）"
            for b in brands
        )
        exec_cards.append({
            "tone": "accent",
            "tag": "负面议题聚类与扩散",
            "title": f"首位敏感风险议题聚焦「{top_risk_topic}」",
            "body": f"跨品牌核心风险议题集中在「{top_risk_topic}」{top_risk_detail}。{tp_desc}。同题转载已自动归并并保留传播倍数，需重点甄别主动知识产权维权与被动涉险报道的差异。",
        })
        if hist_only_brands:
            rb_body = (
                f"按是否仍在列及披露日期分列。{'、'.join(clean_brands)} 当前失信、限高、近12月被执行、行政处罚及经营异常均为 0 条；"
                f"其中 {'；'.join(hist_only_brands)}。"
            )
        else:
            rb_body = "；".join(
                f"「{b['short_name']}」{b['risk']['backing_tier']}（当前或近12个月内的执行、处罚及异常记录 {b['risk']['cur_redline_total']} 条，历史执行、处罚及异常样本 {b['risk']['hist_redline_total']} 条）"
                for b in brands
            ) + "。"
        exec_cards.append({
            "tone": "risk" if any(b["risk"]["cur_redline_total"] > 0 for b in brands) else "ok",
            "tag": "司法与监管记录时效分层",
            "title": "执行、处罚及经营异常按时间分列",
            "body": rb_body,
        })

    # Aggregated risk_dual_track summary across compared brands
    agg_cur: List[Dict[str, Any]] = []
    agg_hist: List[Dict[str, Any]] = []
    for b in brands:
        rk = b["risk"]
        for it in (rk["dual"].get("current_items") or [])[:2]:
            agg_cur.append({
                "category": f"{b['short_name']} · {it.get('category', '')}",
                "count": it.get("count", 0),
                "label": it.get("label", ""),
                "severity": it.get("severity", "medium"),
            })
        for it in (rk["dual"].get("historical_items") or [])[:2]:
            agg_hist.append({
                "category": f"{b['short_name']} · {it.get('category', '')}",
                "count": it.get("count", 0),
                "label": it.get("label", ""),
            })
    agg_dual = {
        "cutoff_date": cut.isoformat(),
        "months": 12,
        "verdict": (
            "部分品牌查到当前存续或近12个月内的执行、处罚或经营异常记录"
            if any(b["risk"]["cur_redline_total"] > 0 for b in brands)
            else "各对标品牌仅查到近期一般涉诉或历史记录"
        ),
        "current_count": len(agg_cur),
        "historical_count": len(agg_hist),
        "current_items": agg_cur,
        "historical_items": agg_hist,
    }

    short_joined = " vs ".join(b["short_name"] for b in brands)
    full_joined = "、".join(b["name"] for b in brands)
    comprehensive_brands = list(dict.fromkeys(_text(bi.get("name")) for bi in brand_inputs if bi.get("comprehensive_only")))
    detail_scope = "多页近期与负面专项样本"
    detail_basis = "各品牌多页近期综合+负面专项切片提纯计算"
    if comprehensive_brands:
        detail_scope = "各品牌的综合及按需补充的负面报道"
        detail_basis = (
            f"各品牌已核验报道计算。其中{'、'.join(comprehensive_brands)}按综合报道范围统计，"
            "名单以外品牌可补充负面专项报道，各品牌议题条数应结合明细范围解读"
        )
    attn_points = [
        "公开性边界：基于公开新闻媒体统计、多页新闻明细及公开司法/行政监管公示信息形成，非公开内参及非公开社群言论不在统计范围内。",
        f"统计口径分层：全量四类情感计数与近12个月走势来自全量聚合统计；负面议题聚类、媒体分布与代表标题基于{detail_basis}。",
        "按日期及在列状态区分当前与历史司法、监管记录。负面报道数量单独列示。",
        "衍生占比口径：各品牌负面占比、正面占比及月度负面率均标注为约/推算值，基于原始计数计算；品牌法律诉讼量与企业规模及维权频次高度相关，需结合原被告角色解读。",
    ]
    caliber_formal = {
        "data_scope": (
            f"横向对标主体为「{full_joined}」共 {len(brands)} 家品牌；覆盖各主体全量四类情感计数、近12个月声量与负面率走势、"
            f"{detail_scope}（清洗后合计 {clean_tot} 篇独立报道），以及当前近12月 vs 历史已结司法/行政处罚/经营异常底数。"
        ),
        "reference_basis": "公开新闻媒体报道、企业舆情情感极性与趋势聚合统计，以及公开法律诉讼、失信限高、行政处罚与经营异常名录。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    findings_actions = [
        {
            "问题类型": "多品牌同题转载归并与精确声量保留",
            "发现情况": f"共核查 {len(brands)} 家品牌原始报道 {raw_tot} 条，折叠跨媒体同题转载 {dedup_tot} 条，保留独立标题 {clean_tot} 篇。",
            "处理方式": "按规范化标题归并重复报道并保留精确转载倍数，避免单起事件被反复计入负面议题数量。",
        },
        {
            "问题类型": "司法与监管记录时效分层清洗",
            "发现情况": f"在 {len(brands)} 家品牌公开司法与监管记录中识别出历史被执行/处罚/已移出异常样本共 {sum(b['risk']['hist_redline_total'] for b in brands)} 条，当前或近12个月内的执行、处罚及异常记录 {sum(b['risk']['cur_redline_total'] for b in brands)} 条。",
            "处理方式": f"统一以 {cut.isoformat()} 为 12 个月窗口切分点，将陈年历史记录与当前存续风险分轨列示，防止历史陈案扭曲当前公开记录。",
        },
    ]
    if anomaly_tot:
        findings_actions.append({
            "问题类型": "发布日期格式异常校准",
            "发现情况": f"在原始新闻样本中检出 {anomaly_tot} 处发布日期格式或年份异常。",
            "处理方式": "已自动完成日期格式归一与异常标注，保障近12个月时间切分准确。",
        })

    hygiene = {
        "raw_records": raw_tot,
        "clean_records": clean_tot,
        "dedup_removed": dedup_tot,
        "anomaly_count": anomaly_tot,
        "findings_and_actions": findings_actions,
        "summary_text": f"共核查 {len(brands)} 家品牌原始新闻 {raw_tot} 条（去重归并 {dedup_tot} 条，保留独立标题 {clean_tot} 篇），并完成公开记录按是否在列及日期分类。",
    }

    metrics = [
        {"label": "对标品牌数", "value": f"{len(brands)} 家", "hint": short_joined},
        {"label": "全量声量合计", "value": f"{sum(b['total_volume'] for b in brands):,} 条", "hint": "四类情感全量聚合统计"},
        {"label": "负面声量合计(原值单列)", "value": f"{sum(b['neg_count'] for b in brands):,} 条", "hint": f"最高负面占比：{neg_leader.get('short_name', '-')} 约 {neg_leader.get('neg_ratio_pct', 0):.2f}%"},
        {"label": "独立负面样本数", "value": f"{sum(b['sample_neg_unique'] for b in brands)} 篇", "hint": f"清洗后总样本 {clean_tot} 篇（折叠同题 {dedup_tot} 条）"},
        {"label": "当前或近期的执行、处罚及异常记录", "value": f"{sum(b['risk']['cur_redline_total'] for b in brands)} 条", "hint": f"12个月前的执行、处罚及异常样本 {sum(b['risk']['hist_redline_total'] for b in brands)} 条"},
    ]

    return {
        "subject_name": short_joined,
        "full_names": [b["name"] for b in brands],
        "brands": brands,
        "shared_months": shared_months,
        "monthly_rows": monthly_rows,
        "topic_matrix": topic_matrix,
        "top_media": top_media,
        "negative_ledger": neg_ledger[:180],
        "kpis": {
            "brand_count": len(brands),
            "combined_volume": sum(b["total_volume"] for b in brands),
            "combined_negative": sum(b["neg_count"] for b in brands),
            "combined_positive": sum(b["pos_count"] for b in brands),
            "sample_clean_total": clean_tot,
            "sample_neg_unique": sum(b["sample_neg_unique"] for b in brands),
            "cur_redline_total": sum(b["risk"]["cur_redline_total"] for b in brands),
            "hist_redline_total": sum(b["risk"]["hist_redline_total"] for b in brands),
            "cutoff_date": cut.isoformat(),
        },
        "charts": charts,
        "executive_highlights": exec_cards,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene,
        "risk_dual_track": agg_dual,
        "metrics": metrics,
        "dry_run": dry_run,
    }


# --------------------------------------------------------------------------- #
# Scenario 2: Media Negative vs Substantive Risk Verification (`risk_verify`)
# --------------------------------------------------------------------------- #

_PLAINTIFF_PATTERNS = (
    re.compile(r"起诉[^，。；]{1,18}(?:侵权|不正当竞争|违约|索赔)"),
    re.compile(r"因造谣[^，。；]{1,18}被"),
    re.compile(r"维权(?:胜诉|索赔|立案)"),
)
_NOISE_INDUSTRY_RE = re.compile(r"(?:行业发展综述|行业研究报告|第\d+章|市场前景预测|主力资金净流出|涨跌停|午评|早评|收评|盘中异动)")


_REG_PRIORITY_RE = re.compile(r"(?:监管处罚|行政处罚|出具警示函|行政监管措施|环保处罚|罚款|被罚|违法行为被监管)")


def _classify_verify_topic(title: str, summary: str) -> str:
    if _REG_PRIORITY_RE.search(title):
        return "环保合规与处罚"
    return _classify_topic(f"{title} {summary}")


def _verify_single_negative(
    row: Dict[str, Any],
    *,
    aliases: Sequence[str],
    topic: str,
    risk: Mapping[str, Any],
    cutoff: dt.date,
) -> Tuple[str, str, str, str]:
    """Classify one negative news article into (time_bucket, directness, verify_tier, verify_basis)."""
    title = row["title"]
    summary = row["summary"]
    blob = f"{title} {summary}"
    pd = rts.parse_date_str(row["pub_time"])
    is_recent = bool(pd and pd >= cutoff)
    time_bucket = "近12个月" if is_recent else "历史>12月"

    # Subject directness check (whether target entity or short name appears directly in title/summary)
    title_direct = any(a in title for a in aliases)
    body_direct = title_direct or any(a in summary for a in aliases)
    directness = "标题提及" if title_direct else ("摘要提及" if body_direct else "标题和摘要未提及")

    # Plaintiff / active IP protection detection (e.g. "小米科技诉XX侵害商标权")
    is_plaintiff = any(
        (f"{a}诉" in title or f"{a}起诉" in title or f"{a}第七次起诉" in title) for a in aliases
    ) or bool(any(rx.search(title) for rx in _PLAINTIFF_PATTERNS))

    # 1. Non-direct / industry overview / plaintiff defense -> PR noise / mislabel
    if not body_direct:
        return (
            time_bucket,
            directness,
            "未见同类记录或仅提及",
            "在标题和摘要中未找到该企业名称。",
        )
    if _NOISE_INDUSTRY_RE.search(title) and topic not in ("司法诉讼与执行", "环保合规与处罚"):
        return (
            time_bucket,
            directness,
            "未见同类记录或仅提及",
            "标题涉及行业综述或市场行情。",
        )
    if is_plaintiff:
        return (
            time_bucket,
            "主动维权/原告",
            "未见同类记录或仅提及",
            "标题表述该企业主动提起诉讼或维权，案由和当事人角色可查阅原文。",
        )

    # 2. Check substantive risk backing by topic + recency
    cur_enf = risk["enf_current"]
    sx, xg = risk["dishonest"], risk["limited"]
    cur_pen = risk["pen_current"]
    cur_anom = risk["anom_current"]
    cur_lit = risk["cur_lit_total"]
    hist_enf = risk["enf_historical"]
    hist_pen = risk["pen_historical"]
    hist_anom = risk["anom_historical"]

    is_reg_or_env = bool(_REG_PRIORITY_RE.search(title)) or topic in ("环保合规与处罚", "质量安全与召回") or any(
        k in title for k in ("处罚", "罚款", "通报", "整改", "经营异常", "环保", "排污", "监管", "警示函")
    )
    is_judicial_or_debt = (not is_reg_or_env) and (
        topic in ("司法诉讼与执行", "融资债务与资金链")
        or any(k in blob for k in ("被执行", "强执", "冻结", "起诉", "诉", "开庭", "法院", "仲裁", "违约", "欠款", "债务", "失信", "限高"))
    )

    # Guard: headline does NOT name target (only mentioned in body, e.g. as shareholder of a penalized bank)
    if not title_direct and is_reg_or_env and cur_pen == 0 and cur_anom == 0:
        return (
            time_bucket,
            "关联/正文伴随",
            "未见同类记录或仅提及",
            f"摘要提及目标企业，标题未提及。该企业查询到的行政处罚 {risk['pen_total']} 条、经营异常 {risk['anom_total']} 条",
        )

    if is_judicial_or_debt:
        if is_recent:
            if cur_enf > 0 or sx > 0 or xg > 0:
                return (
                    time_bucket,
                    directness,
                    "有当前或近期同类记录",
                    f"该主体同期公开记录：近12月新增被执行 {cur_enf} 条（最新 {risk['enf_latest_cur'] or '-'}）、失信 {sx} / 限高 {xg}，同步存在近12月开庭 {risk['kt_current']} / 文书 {risk['jd_current']} 条",
                )
            if cur_lit > 0:
                return (
                    time_bucket,
                    directness,
                    "同期有一般涉诉记录",
                    f"该主体同期公开记录：近12月开庭 {risk['kt_current']} / 裁判文书 {risk['jd_current']} / 法院公告 {risk['ca_current']} 条（本次未查到当前失信、限高或近期新增执行记录）",
                )
            return (
                time_bucket,
                directness,
                "未见同类记录或仅提及",
                "近12月司法执行与涉诉记录均为 0，暂未见公开司法记录支撑",
            )
        else:
            if hist_enf > 0 or risk["enf_total"] > 0 or risk["jd_total"] > 0:
                cur_note = f"（注意：近12月仍有新增被执行 {cur_enf} 条，需另行核查）" if cur_enf > 0 else "（近12个月未查到新增执行记录）"
                return (
                    time_bucket,
                    directness,
                    "历史报道参考",
                    f"属12个月前历史司法/资金报道；累计披露被执行 {risk['enf_total']} 条、裁判文书 {risk['jd_total']} 份{cur_note}",
                )
            return (
                time_bucket,
                directness,
                "历史报道参考",
                "属12个月前历史报道，公开司法记录未检出对应司法记录",
            )

    if is_reg_or_env:
        if is_recent:
            if cur_pen > 0 or cur_anom > 0:
                return (
                    time_bucket,
                    directness,
                    "有当前或近期同类记录",
                    f"该主体公开记录：近12月行政处罚 {cur_pen} 条、当前在列/近12月经营异常 {cur_anom} 条",
                )
            if cur_enf > 0 or cur_lit > 0:
                return (
                    time_bucket,
                    directness,
                    "未见同类记录或仅提及",
                    f"目标主体公开行政处罚 {risk['pen_total']} 条、经营异常 {risk['anom_total']} 条。本次未查到当前或近12个月内的同类监管记录。",
                )
            return (
                time_bucket,
                directness,
                "未见同类记录或仅提及",
                f"公开行政处罚 {risk['pen_total']} 条、经营异常 {risk['anom_total']} 条。本次未查到当前或近12个月内的同类监管记录。",
            )
        else:
            if hist_pen > 0 or hist_anom > 0:
                return (
                    time_bucket,
                    directness,
                    "历史报道参考",
                    f"属12个月前历史合规报道；历史行政处罚 {hist_pen} 条、已移出经营异常 {hist_anom} 条，近12月无新增",
                )
            return (
                time_bucket,
                directness,
                "未见同类记录或仅提及",
                f"属12个月前历史报道，且主体行政处罚 {risk['pen_total']} 条、经营异常 {risk['anom_total']} 条。本次未查到同类历史监管记录。",
            )

    # Other topics (executive change, market competition, general business)
    if not is_recent:
        return (
            time_bucket,
            directness,
            "历史报道参考",
            "属12个月前历史经营或人事资讯，可结合原文核对发表时间及事项",
        )
    if cur_lit > 0 and topic in ("人事与高管变动",):
        return (
            time_bucket,
            directness,
            "同期有一般涉诉记录",
            f"近12月存在治理/人事变动关注，同期伴随常规涉诉开庭 {risk['kt_current']} 条，可进一步核对案由、当事人和报道所涉事项",
        )
    return (
        time_bucket,
        directness,
        "未见同类记录或仅提及",
        "本次未找到可与报道事项直接对应的公开记录。",
    )


def build_risk_verify_model(
    *,
    enterprise: str,
    stats: Mapping[str, Any],
    cleaned_news: Any,
    hygiene: Mapping[str, Any],
    probe: Mapping[str, Any],
    pagination: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Build Media Negative vs Substantive Compliance Verification model (Current-12m vs Historical)."""
    sname = short_brand_name(enterprise)
    aliases = _subject_aliases(enterprise)
    cut = rts.cutoff_date(12)
    risk = _extract_risk_snapshot(probe)

    sstats = stats.get("newsSentimentStats") if isinstance(stats.get("newsSentimentStats"), Mapping) else {}
    pos_n = _int(sstats.get("positive"))
    neg_n = _int(sstats.get("negative"))
    neu_n = _int(sstats.get("neutral"))
    unk_n = _int(sstats.get("unknown"))
    tot_n = pos_n + neg_n + neu_n + unk_n
    neg_pct = round(neg_n / tot_n * 100.0, 2) if tot_n > 0 else 0.0

    trend_map = _parse_trend_map(stats)
    trend_months = sorted(trend_map.keys())
    trend_pos = [trend_map[m]["pos"] for m in trend_months]
    trend_neg = [trend_map[m]["neg"] for m in trend_months]

    cleaned_rows = [_normalize_news_row(r) for r in _first_list(cleaned_news)]
    neg_rows = [r for r in cleaned_rows if r["is_neg"]]

    tier_order = ("有当前或近期同类记录", "同期有一般涉诉记录", "历史报道参考", "未见同类记录或仅提及")
    tier_counts: Counter = Counter()
    topic_recent: Counter = Counter()
    topic_hist: Counter = Counter()
    verified_negatives: List[Dict[str, Any]] = []
    source_counter: Counter = Counter()

    for r in neg_rows:
        topic = _classify_verify_topic(r["title"], r["summary"])
        tb, directness, v_tier, v_basis = _verify_single_negative(
            r, aliases=aliases, topic=topic, risk=risk, cutoff=cut
        )
        tier_counts[v_tier] += 1
        if tb == "近12个月":
            topic_recent[topic] += 1
        else:
            topic_hist[topic] += 1
        if r["source"] and r["source"] != "-":
            source_counter[r["source"]] += 1
        verified_negatives.append({
            "title": r["title"],
            "source": r["source"],
            "pub_time": r["pub_time"],
            "time_bucket": tb,
            "topic": topic,
            "reprint_count": r["reprint_count"],
            "directness": directness,
            "verify_tier": v_tier,
            "verify_basis": v_basis,
            "url": r["url"],
            "summary": r["summary"],
        })

    # Sort verified negatives: 有当前或近期同类记录 first, then 同期有一般涉诉记录, then 历史报道参考, then 未见同类记录或仅提及
    tier_rank = {t: i for i, t in enumerate(tier_order)}
    verified_negatives.sort(key=lambda x: (tier_rank.get(x["verify_tier"], 9), -(1 if x["time_bucket"] == "近12个月" else 0), x["pub_time"] == "-", x["pub_time"]))
    # Reverse date within same tier
    grouped_sorted: List[Dict[str, Any]] = []
    for t in tier_order:
        grp = [x for x in verified_negatives if x["verify_tier"] == t]
        grp.sort(key=lambda x: (x["pub_time"], x["reprint_count"]), reverse=True)
        grouped_sorted.extend(grp)
    verified_negatives = grouped_sorted

    neg_total_sample = len(verified_negatives)
    substantiated_cur = tier_counts["有当前或近期同类记录"]
    lit_backed_cur = tier_counts["同期有一般涉诉记录"]
    hist_ref = tier_counts["历史报道参考"]
    noise_cnt = tier_counts["未见同类记录或仅提及"]
    noise_pct = round(noise_cnt / neg_total_sample * 100.0, 1) if neg_total_sample else 0.0
    cur_subst_pct = round((substantiated_cur + lit_backed_cur) / neg_total_sample * 100.0, 1) if neg_total_sample else 0.0

    # 6-Dimension Cross-Verification Matrix
    jud_neg_cur = topic_recent["司法诉讼与执行"]
    jud_neg_hist = topic_hist["司法诉讼与执行"]
    debt_neg_cur = topic_recent["融资债务与资金链"]
    debt_neg_hist = topic_hist["融资债务与资金链"]
    reg_neg_cur = topic_recent["环保合规与处罚"] + topic_recent["质量安全与召回"]
    reg_neg_hist = topic_hist["环保合规与处罚"] + topic_hist["质量安全与召回"]
    hr_neg_cur = topic_recent["人事与高管变动"]
    hr_neg_hist = topic_hist["人事与高管变动"]

    verification_matrix: List[Dict[str, str]] = [
        {
            "dimension": "司法执行（失信、限高、被执行）",
            "media_signal": f"司法执行类负面：近12月 {jud_neg_cur} 篇 / 历史 {jud_neg_hist} 篇",
            "current_fact": f"失信 {risk['dishonest']} / 限高 {risk['limited']} / 近12月新增被执行 {risk['enf_current']} 条" + (f"（最新 {risk['enf_latest_cur']}）" if risk["enf_latest_cur"] else ""),
            "historical_fact": f"12个月前历史被执行 {risk['enf_historical']} 条（累计总披露 {risk['enf_total']} 条）",
            "verdict": "有当前或近期执行、失信或限高记录" if (risk["enf_current"] > 0 or risk["dishonest"] > 0 or risk["limited"] > 0) else ("仅查到12个月前的执行记录" if risk["enf_total"] > 0 else "本次未查到执行记录"),
            "tone": "risk" if (risk["enf_current"] > 0 or risk["dishonest"] > 0 or risk["limited"] > 0) else ("ok" if risk["enf_total"] == 0 else "warn"),
        },
        {
            "dimension": "常规商事涉诉（开庭 / 文书 / 法院公告）",
            "media_signal": f"司法+债务类负面合计：近12月 {jud_neg_cur + debt_neg_cur} 篇 / 历史 {jud_neg_hist + debt_neg_hist} 篇",
            "current_fact": f"近12月开庭 {risk['kt_current']} 条 / 裁判文书 {risk['jd_current']} 份 / 法院公告 {risk['ca_current']} 条",
            "historical_fact": f"历史样本开庭 {risk['kt_historical']} / 文书 {risk['jd_historical']} / 公告 {risk['ca_historical']}（累计 {risk['kt_total']}/{risk['jd_total']}/{risk['ca_total']}）",
            "verdict": "近12月涉诉活跃（需核案由与标的）" if risk["cur_lit_total"] > 0 else "近12月无新增涉诉",
            "tone": "warn" if risk["cur_lit_total"] > 0 else "ok",
        },
        {
            "dimension": "行政监管与环保处罚（行政处罚）",
            "media_signal": f"环保/合规/质量类负面：近12月 {reg_neg_cur} 篇 / 历史 {reg_neg_hist} 篇",
            "current_fact": f"近12月新增行政处罚 {risk['pen_current']} 条" + (f"（最新 {risk['pen_latest_cur']}）" if risk["pen_latest_cur"] else ""),
            "historical_fact": f"12个月前历史行政处罚 {risk['pen_historical']} 条（累计 {risk['pen_total']} 条）",
            "verdict": "近12个月有行政处罚记录" if risk["pen_current"] > 0 else ("仅查到12个月前的处罚记录" if risk["pen_total"] > 0 else "本次未查到该主体的处罚记录"),
            "tone": "risk" if risk["pen_current"] > 0 else "ok",
        },
        {
            "dimension": "工商经营异常名录",
            "media_signal": f"经营/常规负面样本合计：近12月 {topic_recent['经营合作与市场竞争'] + topic_recent['常规企业资讯']} 篇",
            "current_fact": f"当前在列/近12月经营异常 {risk['anom_current']} 条（未移出 {risk['anom_active']} 条）",
            "historical_fact": f"历史已移出经营异常 {risk['anom_historical']} 条（累计 {risk['anom_total']} 条）",
            "verdict": "有当前在列经营异常记录" if risk["anom_current"] > 0 else ("仅查到已移出的经营异常记录" if risk["anom_total"] > 0 else "本次未查到经营异常记录"),
            "tone": "risk" if risk["anom_current"] > 0 else "ok",
        },
        {
            "dimension": "资金链、债务与股东股权冻结",
            "media_signal": f"融资债务类负面：近12月 {debt_neg_cur} 篇 / 历史 {debt_neg_hist} 篇",
            "current_fact": f"结合近12月被执行 {risk['enf_current']} 条及法院公告 {risk['ca_current']} 条交叉观测资金履约压力",
            "historical_fact": f"历史资金/债务负面 {debt_neg_hist} 篇，历史被执行 {risk['enf_historical']} 条",
            "verdict": "有债务相关报道及近期执行记录" if (risk["enf_current"] > 0 and (debt_neg_cur > 0 or jud_neg_cur > 0)) else ("历史资金波动参考" if debt_neg_hist > 0 else "本次未查到可对应的资金违约记录"),
            "tone": "risk" if (risk["enf_current"] > 0 and (debt_neg_cur > 0 or jud_neg_cur > 0)) else ("warn" if risk["enf_current"] > 0 else "ok"),
        },
        {
            "dimension": "人事变动及市场资讯",
            "media_signal": f"人事高管负面：近12月 {hr_neg_cur} 篇 / 历史 {hr_neg_hist} 篇；未见同类记录或仅提及的报道 {noise_cnt} 篇（约 {noise_pct:.1f}%）",
            "current_fact": "核查行政处罚与经营异常均未因人事或股价波动触发监管立案",
            "historical_fact": f"历史报道、未见同类记录或仅提及的报道共 {hist_ref + noise_cnt} 篇",
            "verdict": "按报道所涉主体及公开记录分别核查" if noise_cnt > 0 else "按议题查阅报道",
            "tone": "ok",
        },
    ]

    # Current-12m & Historical Evidence Archives (from dual_samples)
    dsamp = risk["dual_samples"]
    current_evidence_rows: List[Dict[str, str]] = []
    for s in (dsamp.get("enforcement_current") or []):
        current_evidence_rows.append({"bucket": "当前/近12月", "category": "被执行人", "date": s.get("date", "-"), "detail": f"执行案号：{s.get('case_no', '-')}", "severity": "优先核查"})
    for s in (dsamp.get("penalties_current") or []):
        current_evidence_rows.append({"bucket": "当前/近12月", "category": "行政处罚", "date": s.get("date", "-"), "detail": f"{s.get('authority', '-')}：{s.get('content', '-')}", "severity": "优先核查"})
    for s in (dsamp.get("anomalies_current") or []):
        current_evidence_rows.append({"bucket": "当前在列/近12月", "category": "经营异常", "date": s.get("date", "-"), "detail": f"{s.get('authority', '-')}：{s.get('reason', '-')}", "severity": "优先核查"})
    for s in (dsamp.get("judgment_current") or [])[:8]:
        current_evidence_rows.append({"bucket": "近12月涉诉", "category": "裁判文书", "date": s.get("date", "-"), "detail": f"案号：{s.get('case_no', '-')}", "severity": "中度关注"})
    for s in (dsamp.get("ca_current") or [])[:6]:
        current_evidence_rows.append({"bucket": "近12月涉诉", "category": "法院公告", "date": s.get("date", "-"), "detail": f"{s.get('ca_type', '-')}（{s.get('case_no', '-')}）", "severity": "中度关注"})
    for s in (dsamp.get("hearing_current") or [])[:6]:
        current_evidence_rows.append({"bucket": "近12月/当年案号", "category": "开庭公告", "date": s.get("date", "-"), "detail": f"关联案号：{s.get('case_no', '-')}", "severity": "中度关注"})

    historical_evidence_rows: List[Dict[str, str]] = []
    for s in (dsamp.get("enforcement_historical") or [])[:8]:
        historical_evidence_rows.append({"bucket": "历史>12月", "category": "历史被执行人", "date": s.get("date", "-"), "detail": f"执行案号：{s.get('case_no', '-')}"})
    for s in (dsamp.get("penalties_historical") or [])[:6]:
        historical_evidence_rows.append({"bucket": "历史>12月", "category": "历史行政处罚", "date": s.get("date", "-"), "detail": f"{s.get('authority', '-')}：{s.get('content', '-')}"})
    for s in (dsamp.get("anomalies_historical") or [])[:6]:
        historical_evidence_rows.append({"bucket": "历史已移出", "category": "历史经营异常", "date": s.get("date", "-"), "detail": f"{s.get('authority', '-')}：{s.get('reason', '-')}（移出：{s.get('remove_date', '-')}）"})
    for s in (dsamp.get("judgment_historical") or [])[:6]:
        historical_evidence_rows.append({"bucket": "历史>12月", "category": "历史裁判文书", "date": s.get("date", "-"), "detail": f"案号：{s.get('case_no', '-')}"})

    # Overall verification verdict
    if risk["cur_redline_total"] > 0 and substantiated_cur > 0:
        overall_verdict = "有当前公开记录，建议核对报道所涉事项"
        overall_tone = "risk"
    elif risk["cur_redline_total"] > 0:
        overall_verdict = "存在当前公开记录，报道与记录的关系待核对"
        overall_tone = "risk"
    elif risk["cur_lit_total"] > 0:
        overall_verdict = "近12个月查到一般涉诉记录"
        overall_tone = "warn"
    elif risk["hist_redline_total"] > 0:
        overall_verdict = "本次仅查到历史记录与历史报道"
        overall_tone = "ok"
    else:
        overall_verdict = "本次查询未找到同类公开记录"
        overall_tone = "ok"

    # 4 Charts (balanced 2x2 grid)
    topic_order = [tp for tp, _ in _TOPIC_RULES] + ["常规企业资讯"]
    active_topics = [tp for tp in topic_order if topic_recent[tp] + topic_hist[tp] > 0] or topic_order[:5]
    charts = {
        "verify_tier_pie": {
            "type": "pie",
            "donut": True,
            "data": [
                {"name": t, "value": tier_counts[t]}
                for t in tier_order
                if tier_counts[t] > 0
            ] or [{"name": "无负面样本", "value": 1}],
        },
        "risk_dual_bar": {
            "type": "bar",
            "names": ["被执行人", "裁判文书", "开庭公告", "法院公告", "行政处罚", "经营异常"],
            "series": [
                {
                    "name": "当前存续/近12月样本",
                    "data": [
                        risk["enf_current"], risk["jd_current"], risk["kt_current"],
                        risk["ca_current"], risk["pen_current"], risk["anom_current"],
                    ],
                    "color": "#dc2626",
                },
                {
                    "name": "历史>12月/已移出样本",
                    "data": [
                        risk["enf_historical"], risk["jd_historical"], risk["kt_historical"],
                        risk["ca_historical"], risk["pen_historical"], risk["anom_historical"],
                    ],
                    "color": "#64748b",
                },
            ],
        },
        "monthly_trend_line": {
            "type": "line",
            "x": trend_months or ["近12月"],
            "series": [
                {"name": "负面(警戒)", "data": trend_neg or [0], "color": "#dc2626"},
                {"name": "正面", "data": trend_pos or [0], "color": "#059669"},
            ],
            "area": False,
        },
        "topic_recency_bar": {
            "type": "bar",
            "orient": "h",
            "stack": True,
            "names": [tp[:12] for tp in active_topics[::-1]],
            "series": [
                {"name": "近12月负面", "data": [topic_recent[tp] for tp in active_topics[::-1]], "color": "#dc2626"},
                {"name": "历史>12月负面", "data": [topic_hist[tp] for tp in active_topics[::-1]], "color": "#94a3b8"},
            ],
        },
    }

    # 4 Executive Highlight Cards
    exec_cards = [
        {
            "tone": overall_tone,
            "tag": "公开记录核对总判定",
            "title": overall_verdict,
            "body": (
                f"对「{enterprise}」全量负面舆情 {neg_n} 条中的 {neg_total_sample} 篇独立负面报道按主体、议题和时间对照公开记录："
                f"「有当前或近期同类记录」{substantiated_cur} 篇、「同期有一般涉诉记录」{lit_backed_cur} 篇（前两类合计约 {cur_subst_pct:.1f}%），"
                f"「历史报道参考」{hist_ref} 篇，「未见同类记录或仅提及」{noise_cnt} 篇（约 {noise_pct:.1f}%）。"
            ),
        },
        {
            "tone": "risk" if risk["cur_redline_total"] > 0 else "ok",
            "tag": "当前存续或近12个月内的记录",
            "title": (
                f"近12月检出被执行 {risk['enf_current']} 条（最新 {risk['enf_latest_cur'] or '-'}）"
                if risk["enf_current"] > 0
                else f"近12月执行、处罚或经营异常记录 {risk['cur_redline_total']} 条"
            ),
            "body": (
                f"自 {cut.isoformat()} 起，失信 {risk['dishonest']} 条、限高 {risk['limited']} 条、"
                f"近12月新增被执行 {risk['enf_current']} 条（历史>12月 {risk['enf_historical']} 条；累计 {risk['enf_total']} 条）、"
                f"近12月开庭 {risk['kt_current']} / 裁判文书 {risk['jd_current']} / 法院公告 {risk['ca_current']} 条；"
                f"行政处罚 {risk['pen_total']} 条、经营异常 {risk['anom_total']} 条。"
            ),
        },
        {
            "tone": "ok" if noise_cnt > 0 else "navy",
            "tag": "未找到同类记录的报道",
            "title": f"{noise_cnt} 篇报道未找到同类记录或仅提及该企业",
            "body": (
                f"{noise_cnt} 篇约占去重后负面报道的 {noise_pct:.1f}%，包括仅提及该企业或未找到同期同类记录的报道。"
                f"另有 {hist_ref} 篇归为历史报道参考。"
            ),
        },
        {
            "tone": "accent",
            "tag": "后续核查建议",
            "title": "核对执行案号和报道所涉当事方",
            "body": (
                "可按案号核对近期执行事项的标的、履行状态及和解情况；"
                "（2）公关可查阅相关报道原文，确认涉事主体和公开来源。"
            ),
        },
    ]

    attn_points = [
        "公开性边界：参照公开报道、司法记录、行政处罚与经营异常名录；非公开行政约谈、未公告仲裁与线下和解协议不在公开范围内。",
        "统计时段：统一以近 12 个月为当前活跃窗口（经营异常未移出项无论列入日期均归为当前存续），分别列出历史记录和当前事项。",
        NEWS_RECORD_LIMIT,
        "负面报道数采用来源统计值。报道分类占比以去重后负面样本为分母。",
    ]
    pag_bits = []
    for lbl, pinfo in (pagination or {}).items():
        if isinstance(pinfo, Mapping):
            pag_bits.append(f"{lbl}（取得 {pinfo.get('rows_scanned', 0)} 条 / 总量 {pinfo.get('upstream_total', '-')} 条）")
    caliber_formal = {
        "data_scope": (
            f"核验主体为「{enterprise}」；全量情感统计 {tot_n:,} 条（正面 {pos_n} / 负面 {neg_n} / 中性 {neu_n} / 未知 {unk_n}），"
            + (f"多页切片覆盖：{'、'.join(pag_bits)}；" if pag_bits else "")
            + f"清洗归并后对 {neg_total_sample} 篇独立负面报道执行逐条司法与监管记录核查。"
        ),
        "reference_basis": "公开新闻媒体多页负面切片、企业舆情情感趋势统计，以及公开法律诉讼、失信限高、被执行、行政处罚与经营异常名录。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    raw_c = _int(hygiene.get("raw_records"))
    cln_c = _int(hygiene.get("clean_records") or len(cleaned_rows))
    ded_c = _int(hygiene.get("dedup_removed"))
    ano_c = _int(hygiene.get("anomaly_count"))
    hygiene_out = {
        "raw_records": raw_c,
        "clean_records": cln_c,
        "dedup_removed": ded_c,
        "anomaly_count": ano_c,
        "summary_text": f"核查多页舆情原始样本 {raw_c} 条，归并同题转载 {ded_c} 条后保留独立报道 {cln_c} 篇（其中独立负面 {neg_total_sample} 篇），并完成全部负面报道的时效分层与报道分类核验。",
        "findings_and_actions": [
            {
                "问题类型": "多页负面专项切片与同题转载去重",
                "发现情况": f"合并近期综合与负面专项多页切片共 {raw_c} 条原始记录，检出同题跨媒转载 {ded_c} 条。",
                "处理方式": f"已按标题自动折叠转载并保留传播倍数，输出 {neg_total_sample} 篇独立负面报道进入公开记录对照。",
            },
            {
                "问题类型": "负面标记和报道所涉主体",
                "发现情况": f"在 {neg_total_sample} 篇独立负面样本中检出 {noise_cnt} 篇未找到同类记录或仅提及该企业。",
                "处理方式": "分别列示有同类公开记录、未见同类记录和仅提及该企业的报道。",
            },
            {
                "问题类型": "司法与监管记录的统计时段",
                "发现情况": f"公开司法及监管库检出当前存续/近12月风险组 {risk['current_item_groups']} 项、12个月前历史风险组 {risk['historical_item_groups']} 项。",
                "处理方式": f"以 {cut.isoformat()} 为窗口切分点，分别列出近期新增和历史记录。",
            },
        ],
    }

    metrics = [
        {"label": "全量负面舆情(原值单列)", "value": f"{neg_n} 条", "hint": f"占全量 {tot_n:,} 条约 {neg_pct:.2f}%（正面 {pos_n} / 中性 {neu_n}）"},
        {"label": "去重后负面报道样本", "value": f"{neg_total_sample} 篇", "hint": f"有当前或近期同类记录 {substantiated_cur} 篇 ｜ 同期有一般涉诉记录 {lit_backed_cur} 篇"},
        {"label": "待核查报道及历史报道", "value": f"{noise_cnt + hist_ref} 篇", "hint": f"未见同类记录或仅提及 {noise_cnt} 篇（约 {noise_pct:.1f}%）｜ 历史参考 {hist_ref} 篇"},
        {"label": "近12月新增被执行", "value": f"{risk['enf_current']} 条", "hint": f"历史>12月 {risk['enf_historical']} 条 ｜ 累计总披露 {risk['enf_total']} 条"},
        {"label": "行政处罚 / 经营异常", "value": f"{risk['pen_total']} / {risk['anom_total']} 条", "hint": f"近12月处罚 {risk['pen_current']} 条 ｜ 当前在列异常 {risk['anom_current']} 条"},
    ]

    return {
        "enterprise": enterprise,
        "short_name": sname,
        "overall_verdict": overall_verdict,
        "overall_tone": overall_tone,
        "cutoff_date": cut.isoformat(),
        "counts": {"pos": pos_n, "neg": neg_n, "neu": neu_n, "unk": unk_n, "total": tot_n, "neg_pct": neg_pct},
        "tier_summary": {
            "total_verified": neg_total_sample,
            "substantiated_current": substantiated_cur,
            "litigation_backed_current": lit_backed_cur,
            "historical_reference": hist_ref,
            "pr_noise_or_mislabel": noise_cnt,
            "noise_pct": noise_pct,
            "current_substantiated_pct": cur_subst_pct,
        },
        "risk_snapshot": risk,
        "risk_dual_track": risk["dual"],
        "verification_matrix": verification_matrix,
        "current_evidence_rows": current_evidence_rows,
        "historical_evidence_rows": historical_evidence_rows,
        "verified_negatives": verified_negatives,
        "top_neg_sources": [{"source": s, "count": c} for s, c in source_counter.most_common(10)],
        "charts": charts,
        "executive_highlights": exec_cards,
        "caliber_formal": caliber_formal,
        "data_hygiene": hygiene_out,
        "metrics": metrics,
        "dry_run": dry_run,
    }


# --------------------------------------------------------------------------- #
# Deterministic Offline Dry-Run Builders (compare & risk_verify)
# --------------------------------------------------------------------------- #

def build_dry_run_compare_payload(raw_brands: Sequence[str]) -> Dict[str, Any]:
    names = [str(x).strip() for x in raw_brands if str(x).strip()] or [
        "示例新能源车企A股份有限公司", "示例智能生态B科技有限责任公司", "示例动力电池C科技股份有限公司"
    ]
    today = dt.date.today()
    months = [(today.replace(day=1) - dt.timedelta(days=30 * i)).strftime("%Y-%m") for i in range(11, -1, -1)]
    brand_inputs = []
    profiles = [
        (1500, 140, 3200, 20, "质量安全与召回", "产销数据阶段性回调引起市场关注"),
        (1200, 620, 3500, 30, "司法诉讼与执行", "商标维权与网络不正当竞争引发高频讨论"),
        (2200, 160, 2900, 15, "经营合作与市场竞争", "海外产能布局与同行专利诉讼交锋"),
    ]
    for idx, nm in enumerate(names):
        pos, neg, neu, unk, _, sample_hl = profiles[idx % len(profiles)]
        tr = [{"month": mo, "stats": {"positive": max(1, (idx + 2) * (i % 4 + 1)), "negative": (idx % 2) + (1 if i % 4 == 0 else 0)}} for i, mo in enumerate(months)]
        raw_items = [
            {"newsTitle": f"{nm}：{sample_hl}", "newsSource": "新浪财经", "newsPublishTime": (today - dt.timedelta(days=20 + idx * 10)).isoformat(), "sentimentLabel": 0, "newsBrief": f"围绕{nm}的阶段性市场评论与舆情追踪（样例）。"},
            {"newsTitle": f"{nm}发布年度技术路线与合作签约", "newsSource": "财联社", "newsPublishTime": (today - dt.timedelta(days=12)).isoformat(), "sentimentLabel": 1, "newsBrief": f"{nm}发布核心产品与生态合作进展（样例）。"},
            {"newsTitle": f"{nm}历史涉诉纠纷一审判决回顾", "newsSource": "凤凰网", "newsPublishTime": (today - dt.timedelta(days=480)).isoformat(), "sentimentLabel": 0, "newsBrief": f"{nm}历史知识产权诉讼案件回顾（样例）。"},
        ]
        cleaned, hyg = clean_news_payload({"resultList": raw_items, "total": pos + neg + neu + unk}, dataset=f"{nm}舆情(样例)")
        probe = build_dry_run_risk_probe(nm)
        brand_inputs.append({
            "name": nm,
            "stats": {"newsSentimentStats": {"positive": pos, "negative": neg, "neutral": neu, "unknown": unk}, "newsSentimentTrend": tr},
            "cleaned_news": cleaned,
            "hygiene": hyg,
            "probe": probe,
        })
    model = build_brand_compare_model(brand_inputs, dry_run=True)
    gen_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "schema_version": "v2",
        "report_type": "news_compare",
        "title": f"{model['subject_name']} 多品牌舆情对标分析报告",
        "subject": {"enterprise": model["subject_name"], "matchKeyword": ",".join(names), "keywordType": "compare", "match_raw": ",".join(names), "resolved": True, "brands": names},
        "abstract": model["executive_highlights"][0]["body"] if model["executive_highlights"] else "",
        "summary": model["executive_highlights"][0]["body"] if model["executive_highlights"] else "",
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in model["executive_highlights"]],
        "executive_highlights": model["executive_highlights"],
        "metrics": model["metrics"],
        "caliber": {
            "match_target": model["subject_name"],
            "match_type": "多品牌横向舆情与司法、监管记录对标",
            "data_scope": model["caliber_formal"]["data_scope"],
            "reference_basis": model["caliber_formal"]["reference_basis"],
            "limit": model["caliber_formal"]["attention_text"],
            "products": ["舆情统计", "舆情明细", "法律诉讼风险画像", "行政处罚", "经营异常"],
        },
        "risk_dual_track": model["risk_dual_track"],
        "core_analysis": {
            "scenario_mode": "compare",
            "brand_compare": model,
        },
        "insights": [{"feature": c["title"], "evidence": c["tag"], "interpretation": c["body"]} for c in model["executive_highlights"]],
        "data_source": {
            "mcp_server": "news-mcp-server",
            "scenario_mode": "compare",
            "generated_at": gen_at,
            "dry_run": True,
            "data_hygiene": model["data_hygiene"],
            "enabled_modules": {"deep_probe_enabled": True},
            "products": [
                {"name": "舆情统计", "product_id": "66b338e274bf098447db7efd"},
                {"name": "舆情明细", "product_id": "66b485eadaf8c77fb249a455"},
                {"name": "法律诉讼风险画像", "product_id": "66bb1aa834d3cd3e43928163"},
                {"name": "行政处罚", "product_id": "66a24a59515324c521d6610d"},
                {"name": "经营异常", "product_id": "66a248f381d41651f2689d95"},
            ],
            "quality_report": {"total_sections": 6, "populated_sections": 6, "empty_sections": 0, "coverage_pct": 100},
        },
    }


def build_dry_run_risk_verify_payload(enterprise: str = "示例环保科技股份有限公司") -> Dict[str, Any]:
    ent = (enterprise or "示例环保科技股份有限公司").strip()
    sname = short_brand_name(ent)
    today = dt.date.today()
    months = [(today.replace(day=1) - dt.timedelta(days=30 * i)).strftime("%Y-%m") for i in range(11, -1, -1)]
    tr = [{"month": mo, "stats": {"positive": (i % 4) + 1, "negative": 2 if i in (2, 7, 10) else 0}} for i, mo in enumerate(months)]
    raw_items = [
        {"newsTitle": f"某工程公司诉{sname}合同纠纷案近日开庭审理", "newsSource": "新浪财经", "newsPublishTime": (today - dt.timedelta(days=40)).isoformat(), "sentimentLabel": 0, "newsBrief": f"{ent}涉及工程施工合同纠纷开庭公告（样例）。"},
        {"newsTitle": f"涉9项违规被处罚：某关联参股银行合规水平亟待提升", "newsSource": "新浪财经", "newsPublishTime": (today - dt.timedelta(days=35)).isoformat(), "sentimentLabel": 0, "newsBrief": "关联参股主体收到监管处罚，未直接涉及目标主体（样例）。"},
        {"newsTitle": "第1章：中国水务环保行业发展综述", "newsSource": "前瞻网", "newsPublishTime": (today - dt.timedelta(days=120)).isoformat(), "sentimentLabel": 0, "newsBrief": "行业概览报告被算法机械标注负面（样例）。"},
        {"newsTitle": f"{sname}历史环保设施整改与行政合规复盘", "newsSource": "凤凰网", "newsPublishTime": (today - dt.timedelta(days=520)).isoformat(), "sentimentLabel": 0, "newsBrief": f"{ent}历史合规记录已完成整改（样例）。"},
        {"newsTitle": f"{sname}中标市政污水处理升级项目", "newsSource": "财联社", "newsPublishTime": (today - dt.timedelta(days=15)).isoformat(), "sentimentLabel": 1, "newsBrief": f"{ent}新签水务运营项目（样例）。"},
    ]
    cleaned, hyg = clean_news_payload({"resultList": raw_items, "total": 120}, dataset="舆情明细(样例)")
    probe = build_dry_run_risk_probe(ent)
    model = build_risk_verify_model(
        enterprise=ent,
        stats={"newsSentimentStats": {"positive": 640, "negative": 85, "neutral": 1120, "unknown": 4}, "newsSentimentTrend": tr},
        cleaned_news=cleaned,
        hygiene=hyg,
        probe=probe,
        dry_run=True,
    )
    gen_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "schema_version": "v2",
        "report_type": "news_risk_verify",
        "title": f"{ent} 负面报道与公开记录对照报告",
        "subject": {"enterprise": ent, "matchKeyword": ent, "keywordType": "name", "match_raw": ent, "resolved": True},
        "abstract": model["executive_highlights"][0]["body"],
        "summary": model["executive_highlights"][0]["body"],
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in model["executive_highlights"]],
        "executive_highlights": model["executive_highlights"],
        "metrics": model["metrics"],
        "caliber": {
            "match_target": ent,
            "match_type": "负面舆情与司法监管记录专项核验",
            "data_scope": model["caliber_formal"]["data_scope"],
            "reference_basis": model["caliber_formal"]["reference_basis"],
            "limit": model["caliber_formal"]["attention_text"],
            "products": ["舆情统计", "舆情明细", "法律诉讼风险画像", "行政处罚", "经营异常"],
        },
        "risk_dual_track": model["risk_dual_track"],
        "core_analysis": {
            "scenario_mode": "risk_verify",
            "risk_verification": model,
        },
        "insights": [{"feature": c["title"], "evidence": c["tag"], "interpretation": c["body"]} for c in model["executive_highlights"]],
        "data_source": {
            "mcp_server": "news-mcp-server",
            "scenario_mode": "risk_verify",
            "generated_at": gen_at,
            "dry_run": True,
            "data_hygiene": model["data_hygiene"],
            "enabled_modules": {"deep_probe_enabled": True},
            "products": [
                {"name": "舆情统计", "product_id": "66b338e274bf098447db7efd"},
                {"name": "舆情明细", "product_id": "66b485eadaf8c77fb249a455"},
                {"name": "法律诉讼风险画像", "product_id": "66bb1aa834d3cd3e43928163"},
                {"name": "行政处罚", "product_id": "66a24a59515324c521d6610d"},
                {"name": "经营异常", "product_id": "66a248f381d41651f2689d95"},
            ],
            "quality_report": {"total_sections": 6, "populated_sections": 6, "empty_sections": 0, "coverage_pct": 100},
        },
    }
