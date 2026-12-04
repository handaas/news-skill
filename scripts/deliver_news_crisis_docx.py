#!/usr/bin/env python3
"""Generate PR Crisis Response & Sentiment Exposure Brief (.docx) for news-skill."""
from __future__ import annotations

import pathlib
from typing import Any, Mapping, Sequence

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from news_crisis_model import build_news_crisis_model
from news_forensics import build_news_forensics


_NAVY = "0B3768"
_SLATE = "334155"
_MUTED = "64748B"
_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"
_RED_BG = "FEE2E2"
_AMBER_BG = "FEF3C7"


def _set_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _set_margins(cell, *, top: int = 80, bottom: int = 80, left: int = 120, right: int = 120) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _insert_tbl_borders(tbl_pr, xml_str: str) -> None:
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    borders = parse_xml(xml_str)
    for idx, child in enumerate(list(tbl_pr)):
        if child.tag in (qn("w:shd"), qn("w:tblLayout"), qn("w:tblCellMar"), qn("w:tblLook")):
            tbl_pr.insert(idx, borders)
            return
    tbl_pr.append(borders)


def _set_borders(table, color: str = "CBD5E1") -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        '</w:tblBorders>',
    )


def _cant_split(row) -> None:
    row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))


def _repeat_header(row) -> None:
    row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))


def _run_style(run, *, size: float = 9.5, bold: bool = False, color: str = "0F172A") -> None:
    run.font.name = "PingFang SC"
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _add_section_heading(doc: docx.Document, title: str, note: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(title)
    _run_style(r, size=11.5, bold=True, color=_NAVY)
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_NAVY}"/></w:pBdr>')
    after_bdr = {
        qn("w:shd"), qn("w:tabs"), qn("w:suppressAutoHyphens"), qn("w:kinsoku"), qn("w:wordWrap"),
        qn("w:overflowPunct"), qn("w:topLinePunct"), qn("w:autoSpaceDE"), qn("w:autoSpaceDN"), qn("w:bidi"),
        qn("w:adjustRightInd"), qn("w:snapToGrid"), qn("w:spacing"), qn("w:ind"), qn("w:contextualSpacing"),
        qn("w:mirrorIndents"), qn("w:suppressOverlap"), qn("w:jc"), qn("w:textDirection"), qn("w:textAlignment"),
        qn("w:textboxTightWrap"), qn("w:outlineLvl"), qn("w:divId"), qn("w:cnfStyle"), qn("w:rPr"),
    }
    inserted = False
    for idx, child in enumerate(list(pPr)):
        if child.tag in after_bdr:
            pPr.insert(idx, pBdr)
            inserted = True
            break
    if not inserted:
        pPr.append(pBdr)
    if note:
        np = doc.add_paragraph()
        np.paragraph_format.space_before = Pt(0)
        np.paragraph_format.space_after = Pt(4)
        _run_style(np.add_run(note), size=8.5, color=_MUTED)


def _add_styled_table(doc: docx.Document, headers: Sequence[str], rows: Sequence[Sequence[Any]], *, col_widths_cm: Sequence[float] | None = None, neg_col: int | None = None) -> None:
    if not rows:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(6)
        _run_style(p.add_run("• 当前维度未返回可核查报道条目（不推断声誉无瑕疵，请核对检索过滤条件）。"), size=9.0, color=_MUTED)
        return
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_borders(tbl)
    hdr = tbl.rows[0]
    _repeat_header(hdr)
    _cant_split(hdr)
    for c_i, h in enumerate(headers):
        cell = hdr.cells[c_i]
        _set_shading(cell, _NAVY)
        _set_margins(cell, top=90, bottom=90, left=100, right=100)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        if col_widths_cm and c_i < len(col_widths_cm):
            cell.width = Cm(col_widths_cm[c_i])
        cp = cell.paragraphs[0]
        cp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        cp.paragraph_format.space_after = Pt(0)
        _run_style(cp.add_run(str(h)), size=9.0, bold=True, color="FFFFFF")

    for r_i, r_vals in enumerate(rows, start=1):
        row = tbl.rows[r_i]
        _cant_split(row)
        is_neg = neg_col is not None and neg_col < len(r_vals) and any(k in str(r_vals[neg_col]) for k in ("负", "消极"))
        bg = _RED_BG if is_neg else (_ZEBRA_BG if r_i % 2 == 0 else "FFFFFF")
        for c_i in range(len(headers)):
            val = r_vals[c_i] if c_i < len(r_vals) else "-"
            cell = row.cells[c_i]
            _set_shading(cell, bg)
            _set_margins(cell, top=70, bottom=70, left=100, right=100)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            if col_widths_cm and c_i < len(col_widths_cm):
                cell.width = Cm(col_widths_cm[c_i])
            cp = cell.paragraphs[0]
            cp.paragraph_format.space_after = Pt(0)
            _run_style(cp.add_run(str(val if val not in (None, "") else "-")), size=8.8, bold=(c_i == 0 or is_neg), color="991B1B" if is_neg else "0F172A")


def build_news_crisis_docx(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write News Sentiment Exposure, L3 Forensics & Opt-In L4 Corroboration Brief (.docx)."""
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
    hygiene_text = str((ds.get("data_hygiene") or {}).get("summary_text") or "")
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = docx.Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.0)
    sec.right_margin = Cm(2.0)

    banner = doc.add_table(rows=1, cols=1)
    banner.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = banner.cell(0, 0)
    cell.width = Cm(17.0)
    _set_shading(cell, _NAVY)
    _set_margins(cell, top=180, bottom=180, left=220, right=220)
    _insert_tbl_borders(banner._tbl.tblPr, f'<w:tblBorders {nsdecls("w")}><w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/><w:right w:val="none"/></w:tblBorders>')
    bp1 = cell.paragraphs[0]
    bp1.paragraph_format.space_after = Pt(4)
    _run_style(bp1.add_run(f"{model['subject_name']} · 舆情声誉危机应对与核查专报"), size=15.0, bold=True, color="FFFFFF")
    bp2 = cell.add_paragraph()
    bp2.paragraph_format.space_after = Pt(0)
    _run_style(bp2.add_run(f"预警评级：{model['alert_level']} | 负面舆情单列计数：{model['counts']['neg']} | 生成时间：{model['generated_at']}"), size=9.2, color="E2E8F0")

    fk = forensics.get("summary_kpis") or {}
    overview_rows = [[k["label"], k["value"], k["hint"]] for k in model["kpis"]]
    overview_rows.append(["L3 负面转载放大 / 拐点", f"{fk.get('reprint_amplification', '-')} / {fk.get('spike_months', 0)} 个月", f"首敏感议题：{fk.get('top_sensitive_topic', '-')}；{(forensics.get('volatility') or {}).get('status', '')}"])
    if deep_on:
        corr = forensics.get("risk_corroboration") or {}
        overview_rows.append(["L4 司法/监管实锤核验", corr.get("verdict", "-"), corr.get("summary", "")])

    _add_section_heading(doc, "一、负面声量严守与核心计数概览", hygiene_text or "绝不使用正面舆情数量净额平滑负面声誉记录")
    _add_styled_table(
        doc,
        ["监控指标", "当前值", "口径与边界备注"],
        overview_rows,
        col_widths_cm=[4.2, 3.6, 9.2],
    )

    _add_section_heading(doc, "二、负面舆情优先核查与敏感议题拆解", "请公关与法务团队按条目核实涉事媒体链接与同题转载源头")
    _add_styled_table(
        doc,
        ["新闻标题", "媒体来源", "发布时间", "情感", "内容摘要"],
        [[r["title"], r["source"], r["pub_time"], r["sentiment"], r["summary"]] for r in (model["negative_rows"] or model["news_rows"][:10])],
        col_widths_cm=[4.8, 2.5, 2.2, 1.5, 6.0],
        neg_col=3,
    )
    if forensics.get("topic_taxonomy"):
        _add_styled_table(
            doc,
            ["敏感议题分类", "样本报道数", "负面报道数", "负面占比参考"],
            [[t["topic"], t["total_count"], t["negative_count"], t["neg_ratio_display"]] for t in forensics["topic_taxonomy"]],
            col_widths_cm=[5.5, 3.5, 3.5, 4.5],
        )

    _add_section_heading(doc, "三、传播渠道、共现关联实体与应对口径", "共现不等于控股/供应证实，同题转载需追溯首发媒体")
    _add_styled_table(
        doc,
        ["结构化洞察维度", "事实依据", "危机公关/核查建议"],
        [[i.get("feature", "-"), i.get("evidence", "-"), i.get("interpretation", "-")] for i in model["insights"]],
        col_widths_cm=[3.5, 6.5, 7.0],
    )

    # Chapter 四 (Opt-in): STRICTLY omitted when deep_on=False (chapters remain 一、二、三 cleanly)
    if deep_on:
        corr = forensics.get("risk_corroboration") or {}
        _add_section_heading(
            doc,
            "四、跨风控 MCP 司法与监管实锤核验（舆论噪音 vs 司法实锤）",
            f"核验结论：{corr.get('verdict', '-')} — {corr.get('summary', '')}",
        )
        _add_styled_table(
            doc,
            ["风控核验维度", "跨风控 MCP 检出事实", "与舆情侧交叉比对"],
            [[m["dimension"], m["risk_fact"], m["news_cross_check"]] for m in (corr.get("matrix") or [])],
            col_widths_cm=[4.2, 6.2, 6.6],
        )

    doc.save(out)
    return out
