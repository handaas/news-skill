#!/usr/bin/env python3
"""Generate Sentiment Monitoring, L3 Forensics & Opt-In L4 Risk Corroboration Workbook (.xlsx) for news-skill."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from news_crisis_model import build_news_crisis_model
from news_forensics import build_news_forensics
from v2_visual_kit import sanitize_scope_copy


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_RED_FILL = PatternFill("solid", fgColor="FFFEE2E2")
_WARN_FILL = PatternFill("solid", fgColor="FFFEF3C7")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")
_RED_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF991B1B")

_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, title).font = _TITLE_FONT
    ws.cell(2, 1, subtitle).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    empty_msg: str = "当前未返回对应舆情记录。",
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, empty_msg)
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        is_neg = any(isinstance(v, str) and any(tok in v for tok in ("负面", "消极", "实锤共振", "危机拐点")) for v in row)
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(cur, c_i, val if val not in (None, "") else "-")
            cell.fill = _RED_FILL if is_neg else (_ZEBRA_FILL if zebra else _WHITE_FILL)
            cell.font = _RED_FONT if (is_neg and c_i in (1, 4)) else (_BOLD_FONT if c_i == 1 else _BODY_FONT)
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(str(cell.value), widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(115, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_news_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write News Sentiment Monitor, L3 Forensics & Opt-In L4 Risk Corroboration Workbook (.xlsx)."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    en = ds.get("enabled_modules") or {}
    dry_run = bool(ds.get("dry_run"))
    forensics = core.get("news_forensics")
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else en.get("deep_probe_enabled", True)
    )
    if not isinstance(forensics, Mapping):
        forensics = build_news_forensics(payload, dry_run=dry_run, deep_probe_enabled=deep_on)
    model = core.get("news_crisis") or build_news_crisis_model(payload, dry_run=dry_run)
    hygiene = ds.get("data_hygiene") or {}
    hygiene_text = str(hygiene.get("summary_text") or "")

    wb = openpyxl.Workbook()

    # Sheet 1: 舆情监控总览
    ws1 = wb.active
    ws1.title = "舆情监控总览"
    sub1 = f"预警判定：{model['alert_level']} | 生成时间：{model['generated_at']}" + (f" | 质检：{hygiene_text}" if hygiene_text else "")
    r = _banner(ws1, 3, f"{model['subject_name']} · 舆情声誉监控与预警总览", sub1)
    ws1.cell(r, 1, "一、关键情感计数与核心核验指标（负面原值严格单列）").font = _SEC_FONT
    fk = forensics.get("summary_kpis") or {}
    kpi_rows = [[k["label"], k["value"], k["hint"]] for k in model["kpis"]]
    kpi_rows.append(["负面转载放大倍数", fk.get("reprint_amplification", "-"), f"负面主题聚类 {fk.get('neg_clusters', 0)} 组，首敏感议题：{fk.get('top_sensitive_topic', '-')}"])
    kpi_rows.append(["月度危机拐点", f"{fk.get('spike_months', 0)} 个月", (forensics.get("volatility") or {}).get("status", "-")])
    if deep_on:
        corr = forensics.get("risk_corroboration") or {}
        kpi_rows.append(["司法/监管实锤核验", corr.get("verdict", "-"), corr.get("summary", "司法与监管实锤核验")])
    r = _table(ws1, r + 1, ["指标名称", "当前值", "口径说明"], kpi_rows, [24, 24, 58], wrap_cols={3})
    ws1.cell(r, 1, "二、公关边界与洞察依据").font = _SEC_FONT
    _table(
        ws1, r + 1,
        ["监控维度", "事实依据", "舆情口径提示"],
        [["边界说明", sanitize_scope_copy(d), "严格保留原始负面条目"] for d in model["disclosures"]]
        + [[sanitize_scope_copy(i.get("feature")), sanitize_scope_copy(i.get("evidence")), sanitize_scope_copy(i.get("interpretation"))] for i in model["insights"]],
        [22, 46, 50],
        wrap_cols={2, 3},
    )
    ws1.freeze_panes = "A6"

    # Sheet 2: 情绪趋势与敏感议题
    ws2 = wb.create_sheet("情绪趋势与敏感议题")
    r2 = _banner(ws2, 6, f"{model['subject_name']} · 月度波动拐点、敏感议题分类与转载放大分析", "正面与负面走势严格分列，不净额相减")
    ws2.cell(r2, 1, "一、敏感议题分类矩阵（负面暴露拆解）").font = _SEC_FONT
    tax_rows = [[t["topic"], t["total_count"], t["negative_count"], t["neg_ratio_display"]] for t in (forensics.get("topic_taxonomy") or [])]
    r2 = _table(ws2, r2 + 1, ["敏感议题类别", "样本报道总数", "负面报道数", "负面占比参考"], tax_rows, [24, 16, 16, 18], center_cols={2, 3, 4})

    neg_clusters = list(forensics.get("negative_clusters") or [])
    if neg_clusters:
        ws2.cell(r2, 1, "二、负面事件聚类与通稿转载放大").font = _SEC_FONT
        c_rows = [[c["topic"], c["unique_articles"], c["total_mentions"], f"{c['amplification_factor']}x", c["lead_headline"], c["lead_sources"]] for c in neg_clusters]
        r2 = _table(ws2, r2 + 1, ["负面主题", "独立标题数", "含转载总声量", "放大倍数", "代表负面标题", "传播媒体"], c_rows, [20, 12, 14, 12, 38, 28], wrap_cols={5, 6}, center_cols={2, 3, 4})

    ws2.cell(r2, 1, "三、月度舆情正面 / 负面走势与拐点标注").font = _SEC_FONT
    spike_set = {s["period"]: s["signal"] for s in ((forensics.get("volatility") or {}).get("spike_months") or [])}
    r2 = _table(
        ws2, r2 + 1,
        ["周期/月份", "负面舆情数(单列)", "正面舆情数", "波动拐点提示"],
        [[t["period"], t["neg"], t["pos"], spike_set.get(t["period"], "平稳")] for t in model["trend_rows"]],
        [18, 20, 18, 22],
        center_cols={1, 4},
    )
    ws2.cell(r2, 1, "四、高频媒体来源与关联共现企业").font = _SEC_FONT
    src_rel_rows = (
        [["媒体来源", s["source"], s["count"]] for s in model["news_sources"]]
        + [["共现关联企业", e["name"], e["count"]] for e in model["related_enterprises"]]
    )
    _table(ws2, r2 + 1, ["分类", "名称", "出现次数"], src_rel_rows, [18, 40, 16])
    ws2.freeze_panes = "A5"

    # Sheet 3: 负面与全量舆情台账
    ws3 = wb.create_sheet("负面与全量舆情台账")
    r3 = _banner(ws3, 6, f"{model['subject_name']} · 负面优先核查清单与全量报道样本", f"负面样本 {len(model['negative_rows'])} 条 | 当前页全量样本 {len(model['news_rows'])} 条")
    ordered_rows = model["negative_rows"] + [r for r in model["news_rows"] if r not in model["negative_rows"]]
    _table(
        ws3, r3,
        ["新闻标题", "媒体来源", "发布时间", "情感标签", "内容简介/摘要", "原文链接"],
        [[row["title"], row["source"], row["pub_time"], row["sentiment"], row["summary"], row["url"]] for row in ordered_rows],
        [36, 18, 16, 12, 46, 36],
        wrap_cols={1, 5, 6}, center_cols={3, 4},
        empty_msg="当前返回页未检索到可展示新闻明细。",
    )
    ws3.freeze_panes = "A5"

    # Sheet 4 (Opt-in): 司法监管实锤核验 — skipped completely when --no-deep-probe
    if deep_on:
        ws4 = wb.create_sheet("司法监管实锤核验")
        corr = forensics.get("risk_corroboration") or {}
        r4 = _banner(
            ws4,
            3,
            f"{model['subject_name']} · 司法与监管实锤核验（舆论噪音 vs 司法/监管实锤）",
            f"核验结论：{corr.get('verdict', '-')} ｜ {sanitize_scope_copy(corr.get('summary', ''))}",
        )
        m_rows = [[x["dimension"], x["risk_fact"], x["news_cross_check"]] for x in (corr.get("matrix") or [])]
        r4 = _table(
            ws4, r4,
            ["风控核验维度", "司法与监管检出事实", "与舆情侧交叉比对"],
            m_rows,
            [28, 44, 48],
            wrap_cols={2, 3},
            empty_msg="已完成司法与监管交叉核验，暂未检出对照记录。",
        )
        probe_obj = corr.get("probe") or {}
        pen_samples = list(probe_obj.get("penalties_samples") or [])
        anom_samples = list(probe_obj.get("anomalies_samples") or [])
        if pen_samples or anom_samples:
            ws4.cell(r4, 1, "检出行政处罚与经营异常样本").font = _SEC_FONT
            s_rows = (
                [["行政处罚", p.get("date"), f"{p.get('authority', '-')}：{p.get('content', '-')}"] for p in pen_samples]
                + [["经营异常", a.get("date"), f"{a.get('authority', '-')}：{a.get('reason', '-')}（{'已移出' if a.get('removed') else '在列'}）"] for a in anom_samples]
            )
            _table(ws4, r4 + 1, ["记录类型", "日期", "机关与事由摘要"], s_rows, [18, 16, 72], wrap_cols={3}, center_cols={1, 2})
        ws4.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
