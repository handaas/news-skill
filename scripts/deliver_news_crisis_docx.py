#!/usr/bin/env python3
"""Generate PR Crisis Response & Sentiment Exposure Brief (.docx) for news-skill.

Features:
  - Single-page full-bleed dark-navy hardcover book cover (behind-text wp:anchor A4 artwork
    with >= 6.5 cm bottom safety margin so Page 1 never spills onto Page 2).
  - Page 2 Executive Summary (4-KPI Strip + 2x2 Core Verdict Cards + Chapter Directory).
  - All offline ECharts SVG charts extracted directly from deliver_news_monitor.py and
    batch-rasterized with the cover artwork into 2x Retina PNGs in ONE Playwright Chromium pass,
    embedded cleanly in bordered figure frames alongside their thematic sections.
  - Strict negative-count preservation (never netted by positive mentions), 7-class semantic
    highlighting, formal caliber & data hygiene disclosures, opt-in judicial corroboration,
    and domain glossary.
"""
from __future__ import annotations

import html as _html
import io
import pathlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from deliver_news_monitor import render_news_monitor_html
from news_crisis_model import build_news_crisis_model
from news_forensics import build_news_forensics
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    _extract_caliber,
    _extract_exec_cards,
    _extract_hygiene_summary,
    sanitize_scope_copy,
)

_NAVY = "0B3768"
_COVER_GOLD = "D4AF6A"
_COVER_GOLD_LIGHT = "E2C17A"
_ACCENT = "0369A1"
_SLATE = "334155"
_MUTED = "64748B"
_INK = "0F172A"
_RISK = "B91C1C"
_WARN = "B45309"
_UP = "047857"

_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"
_AMBER_BG = "FEF3C7"
_RED_BG = "FEE2E2"
_GREEN_BG = "ECFDF5"
_PANEL_BG = "F8FAFC"

_CN_NUMS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]

_TONE_STYLE: Dict[str, Tuple[str, str]] = {
    "navy": (_NAVY, _LIGHT_BG),
    "accent": (_ACCENT, _LIGHT_BG),
    "warn": (_WARN, _AMBER_BG),
    "risk": (_RISK, _RED_BG),
    "ok": (_UP, _GREEN_BG),
}

_HL_TOKEN_RE = re.compile(
    r"(?P<tag>【[^】]{1,42}】)"
    r"|(?P<warn>中关注|需人工复核|审慎核查|公开性边界|统计口径分层|纯情绪噪音|同题转载)"
    r"|(?P<risk>高关注|红色预警|危机拐点|负面舆情|司法实锤|实锤共振|失信被执行人?|限制高消费|破产重整|债务违约|监管处罚|负面)"
    r"|(?P<up>高置信(?:（[^）]{1,18}）|\([^)]{1,18}\))?|已核查处理|情绪平稳|未见司法实锤|正面)"
    r"|(?P<act>原件核验|升级风控|公关口径|分级应对|追溯首发|重点核实|监测预警)"
    r"|(?P<kw>「[^」]{1,42}」)"
    r"|(?P<num>(?:约\s*)?\d[\d,]*(?:\.\d+)?(?:\s*(?:亿元|万元|万|%|x|倍|项|条|篇|家|次|个年度|个月|天|年))|\b20\d{2}-\d{2}-\d{2}\b)"
)

_HL_STYLE_MAP: Dict[str, Tuple[str, bool]] = {
    "tag": (_NAVY, True),
    "warn": (_WARN, True),
    "risk": (_RISK, True),
    "up": (_UP, True),
    "act": (_ACCENT, True),
    "kw": (_NAVY, True),
    "num": (_ACCENT, True),
}


def _clean_text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    if isinstance(val, (list, tuple)):
        parts = [str(x).strip() for x in val if x not in (None, "", [], {})]
        txt = "、".join(parts)
    else:
        txt = str(val)
    txt = sanitize_scope_copy(txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or default


def _set_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    after_shd = {qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_shd:
            tc_pr.insert(idx, shd)
            return
    tc_pr.append(shd)


def _set_cell_borders(
    cell,
    *,
    top: Optional[Tuple[str, int]] = None,
    bottom: Optional[Tuple[str, int]] = None,
    left: Optional[Tuple[str, int]] = None,
    right: Optional[Tuple[str, int]] = None,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcBorders")):
        tc_pr.remove(old)
    parts: List[str] = []
    for side, spec in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        if spec is None:
            parts.append(f'<w:{side} w:val="none"/>')
        else:
            col, sz = spec
            parts.append(f'<w:{side} w:val="single" w:sz="{sz}" w:space="0" w:color="{col}"/>')
    bdr = parse_xml(f'<w:tcBorders {nsdecls("w")}>{"".join(parts)}</w:tcBorders>')
    after_bdr = {qn("w:shd"), qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_bdr:
            tc_pr.insert(idx, bdr)
            return
    tc_pr.append(bdr)


def _set_margins(cell, *, top: int = 70, bottom: int = 70, left: int = 100, right: int = 100) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    after_mar = {qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_mar:
            tc_pr.insert(idx, tc_mar)
            return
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


def _set_table_borders(table, inner_color: str = "CBD5E1") -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        '</w:tblBorders>',
    )


def _set_box_borders(table, border_color: str = "CBD5E1", sz: int = 6) -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        '</w:tblBorders>',
    )


def _set_table_exact_width(table, total_dxa: int, col_widths_dxa: Sequence[int]) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.insert(0, tbl_w)
    tbl_w.set(qn("w:w"), str(total_dxa))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_grid = table._tbl.tblGrid
    if tbl_grid is not None:
        for gc, w_dxa in zip(tbl_grid.findall(qn("w:gridCol")), col_widths_dxa):
            gc.set(qn("w:w"), str(w_dxa))


def _set_east_asia_font(run, font_name: str = "PingFang SC") -> None:
    run.font.name = font_name
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_fonts.set(qn("w:eastAsia"), font_name)


def _style_run(run, *, size: float = 9.0, bold: bool = False, color: str = _INK) -> None:
    _set_east_asia_font(run, "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _add_highlighted_runs(
    paragraph,
    text: Any,
    *,
    base_size: float = 8.8,
    base_color: str = _INK,
    base_bold: bool = False,
) -> None:
    clean = _clean_text(text, default="-")
    if clean == "-":
        _style_run(paragraph.add_run("-"), size=base_size, bold=base_bold, color=_MUTED)
        return
    pos = 0
    for m in _HL_TOKEN_RE.finditer(clean):
        if m.start() > pos:
            _style_run(
                paragraph.add_run(clean[pos:m.start()]),
                size=base_size,
                bold=base_bold,
                color=base_color,
            )
        grp = m.lastgroup or "num"
        hl_color, hl_bold = _HL_STYLE_MAP.get(grp, (_ACCENT, True))
        _style_run(paragraph.add_run(m.group(0)), size=base_size, bold=hl_bold, color=hl_color)
        pos = m.end()
    if pos < len(clean):
        _style_run(
            paragraph.add_run(clean[pos:]),
            size=base_size,
            bold=base_bold,
            color=base_color,
        )


def _add_section_heading(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(_clean_text(title, title)), size=11.5, bold=True, color=_NAVY)
    p_pr = p._p.get_or_add_pPr()
    p_bdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_NAVY}"/></w:pBdr>'
    )
    after_bdr = {
        qn("w:shd"), qn("w:tabs"), qn("w:suppressAutoHyphens"), qn("w:kinsoku"),
        qn("w:wordWrap"), qn("w:overflowPunct"), qn("w:topLinePunct"), qn("w:autoSpaceDE"),
        qn("w:autoSpaceDN"), qn("w:bidi"), qn("w:adjustRightInd"), qn("w:snapToGrid"),
        qn("w:spacing"), qn("w:ind"), qn("w:contextualSpacing"), qn("w:mirrorIndents"),
        qn("w:suppressOverlap"), qn("w:jc"), qn("w:textDirection"), qn("w:textAlignment"),
        qn("w:textboxTightWrap"), qn("w:outlineLvl"), qn("w:divId"), qn("w:cnfStyle"), qn("w:rPr"),
    }
    for idx, child in enumerate(list(p_pr)):
        if child.tag in after_bdr:
            p_pr.insert(idx, p_bdr)
            break
    else:
        p_pr.append(p_bdr)
    if subtitle:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(4)
        sp.paragraph_format.keep_with_next = True
        _style_run(sp.add_run(_clean_text(subtitle, "")), size=8.5, color=_MUTED)


def _add_sub_heading(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(_clean_text(title, title)), size=10.0, bold=True, color=_ACCENT)


def _add_callout(
    doc: docx.Document,
    title: str,
    body_lines: Sequence[str],
    *,
    bg_hex: str = _LIGHT_BG,
    border_hex: str = _NAVY,
) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _insert_tbl_borders(
        tbl._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/>'
        f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{border_hex}"/>'
        '<w:bottom w:val="none"/>'
        '<w:right w:val="none"/>'
        '</w:tblBorders>',
    )
    row = tbl.rows[0]
    row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    cell = row.cells[0]
    cell.width = Cm(17.4)
    _set_shading(cell, bg_hex)
    _set_margins(cell, top=80, bottom=80, left=140, right=120)
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(3 if body_lines else 0)
    _style_run(p0.add_run(_clean_text(title, "")), size=9.5, bold=True, color=border_hex)
    for idx, line in enumerate(body_lines):
        if not str(line or "").strip():
            continue
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0 if idx == len(body_lines) - 1 else 3)
        _add_highlighted_runs(p, line, base_size=8.6, base_color=_SLATE)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _add_styled_table(
    doc: docx.Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths_cm: Sequence[float],
    *,
    bold_first_col: bool = True,
    highlight_cols: set[int] | None = None,
    neg_col: int | None = None,
    empty_note: str = "",
    cell_pad_v: int = 58,
) -> None:
    if not rows:
        if empty_note:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(5)
            _style_run(p.add_run(f"• {_clean_text(empty_note, '')}"), size=8.8, color=_MUTED)
        return

    hl_cols = highlight_cols or set()
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)

    hdr_row = tbl.rows[0]
    hdr_tr_pr = hdr_row._tr.get_or_add_trPr()
    hdr_tr_pr.append(OxmlElement("w:tblHeader"))
    hdr_tr_pr.append(OxmlElement("w:cantSplit"))
    for i, h in enumerate(headers):
        c = hdr_row.cells[i]
        c.width = Cm(widths_cm[i])
        _set_shading(c, _NAVY)
        _set_margins(c, top=72, bottom=72, left=92, right=92)
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = c.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        _style_run(p.add_run(_clean_text(h, str(h))), size=8.8, bold=True, color="FFFFFF")

    for r_i, r_vals in enumerate(rows):
        row = tbl.rows[r_i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        is_neg = neg_col is not None and neg_col < len(r_vals) and any(k in str(r_vals[neg_col]) for k in ("负", "消极"))
        bg = _RED_BG if is_neg else (_ZEBRA_BG if r_i % 2 == 1 else "FFFFFF")
        for c_i, val in enumerate(r_vals):
            c = row.cells[c_i]
            c.width = Cm(widths_cm[c_i])
            _set_shading(c, bg)
            _set_margins(c, top=cell_pad_v, bottom=cell_pad_v, left=92, right=92)
            c.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            txt = _clean_text(val, default="-")
            base_col = "991B1B" if is_neg else _INK
            if c_i in hl_cols and not is_neg:
                _add_highlighted_runs(
                    p,
                    txt,
                    base_size=8.4,
                    base_color=base_col,
                    base_bold=(bold_first_col and c_i == 0),
                )
            else:
                _style_run(
                    p.add_run(txt),
                    size=8.4,
                    bold=(bold_first_col and c_i == 0) or is_neg,
                    color=base_col if txt != "-" else _MUTED,
                )

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


# --------------------------------------------------------------------------- #
# Chart Extraction & Single-Batch 2x Retina PNG Rasterizer (Playwright)
# --------------------------------------------------------------------------- #

def _extract_labeled_svgs(monitor_html: str) -> List[Tuple[str, str, str, int]]:
    """Extract all pre-rendered static ECharts SVGs and their titles from monitor_html."""
    charts: List[Tuple[str, str, str, int]] = []
    if not monitor_html or "<svg" not in monitor_html:
        return charts
    for idx, m in enumerate(
        re.finditer(
            r'<div class="chart-card">[\s\S]*?<div class="panel-title">([\s\S]*?)</div>[\s\S]*?(<svg[\s\S]*?</svg>)',
            monitor_html,
        ),
        start=1,
    ):
        raw_title = re.sub(r"<[^>]+>", "", m.group(1))
        title = _clean_text(_html.unescape(raw_title), f"可视化图表 {idx}")
        svg = m.group(2)
        charts.append((f"chart_{idx}", title, svg, 920))
    return charts


def _build_cover_bg_svg() -> str:
    """Build full-bleed A4 (840x1188 = 210x297mm) dark-navy hardcover background SVG (zero text)."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 1188" width="840" height="1188">'
        '<defs>'
        '<linearGradient id="bgTop" x1="0" y1="0" x2="0.85" y2="1">'
        '<stop offset="0%" stop-color="#102F57"/>'
        '<stop offset="52%" stop-color="#0B2444"/>'
        '<stop offset="100%" stop-color="#081B35"/>'
        '</linearGradient>'
        '<linearGradient id="bgBot" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0%" stop-color="#071931"/>'
        '<stop offset="100%" stop-color="#051123"/>'
        '</linearGradient>'
        '<linearGradient id="spineShadow" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0%" stop-color="#030B17" stop-opacity="0.48"/>'
        '<stop offset="100%" stop-color="#030B17" stop-opacity="0"/>'
        '</linearGradient>'
        '</defs>'
        '<rect x="0" y="0" width="840" height="656" fill="url(#bgTop)"/>'
        '<circle cx="760" cy="180" r="330" fill="none" stroke="#60A5FA" stroke-opacity="0.08" stroke-width="1.5"/>'
        '<circle cx="760" cy="180" r="240" fill="none" stroke="#D4AF6A" stroke-opacity="0.10" stroke-width="1.2"/>'
        '<circle cx="760" cy="180" r="150" fill="none" stroke="#93C5FD" stroke-opacity="0.08" stroke-width="1"/>'
        '<line x1="500" y1="0" x2="840" y2="340" stroke="#93C5FD" stroke-opacity="0.06" stroke-width="1"/>'
        '<line x1="580" y1="0" x2="840" y2="260" stroke="#D4AF6A" stroke-opacity="0.08" stroke-width="1"/>'
        '<rect x="0" y="656" width="840" height="532" fill="url(#bgBot)"/>'
        '<rect x="0" y="655" width="840" height="2.2" fill="#D4AF6A"/>'
        '<rect x="0" y="0" width="26" height="1188" fill="url(#spineShadow)"/>'
        '<rect x="0" y="0" width="216" height="22" fill="#D4AF6A"/>'
        '<rect x="216" y="0" width="624" height="22" fill="#0284C7"/>'
        '<rect x="0" y="1170" width="216" height="18" fill="#D4AF6A"/>'
        '<rect x="216" y="1170" width="624" height="18" fill="#0284C7"/>'
        '</svg>'
    )


def _rasterize_svgs_to_png_bytes(items: Sequence[Tuple[str, str, int]]) -> Dict[str, bytes]:
    """Batch-render (key, svg_str, css_width_px) into 2x Retina PNG bytes in ONE Playwright pass."""
    if not items:
        return {}
    blocks: List[str] = []
    for idx, (key, svg, width_px) in enumerate(items):
        is_bleed = key == "_cover_bg"
        wrap_style = (
            f"display:inline-block;background:transparent;padding:0;width:{int(width_px)}px;box-sizing:border-box;"
            if is_bleed
            else f"display:inline-block;background:#ffffff;padding:8px 10px;width:{int(width_px)}px;box-sizing:border-box;"
        )
        blocks.append(
            f'<div class="svg-wrap" id="svg_{idx}" data-key="{_html.escape(key, quote=True)}" style="{wrap_style}">'
            f'{svg}</div>'
        )
    doc_html = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:0;padding:12px;background:#ffffff;"
        "font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif;}"
        ".svg-wrap{margin-bottom:16px;}"
        ".svg-wrap svg{display:block;width:100%;height:auto;}"
        "</style></head><body>" + "".join(blocks) + "</body></html>"
    )
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise RuntimeError(f"Word 图表栅格化需要 Playwright + Chromium：{exc}") from exc

    png_map: Dict[str, bytes] = {}
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1080, "height": 1400}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_content(doc_html, wait_until="load")
            for idx, (key, _, _) in enumerate(items):
                png_bytes = page.locator(f"#svg_{idx}").screenshot(type="png")
                if not png_bytes:
                    raise RuntimeError(f"图表 {key} 栅格化返回空图片")
                png_map[key] = png_bytes
        finally:
            browser.close()
    return png_map


def _add_figure_block(
    doc: docx.Document,
    title: str,
    png_bytes: bytes,
    *,
    width_cm: float = 16.2,
    caption_note: str = "",
) -> None:
    """Embed a crisp 2x Retina chart PNG inside a bordered, page-break-safe figure frame."""
    tbl = doc.add_table(rows=2, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_box_borders(tbl, border_color="CBD5E1", sz=6)

    r0 = tbl.rows[0]
    r0._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    c0 = r0.cells[0]
    c0.width = Cm(17.4)
    _set_shading(c0, _PANEL_BG)
    _set_margins(c0, top=65, bottom=65, left=120, right=120)
    p0 = c0.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(0)
    p0.paragraph_format.keep_with_next = True
    _style_run(p0.add_run(_clean_text(title, "可视化图谱")), size=9.0, bold=True, color=_NAVY)

    r1 = tbl.rows[1]
    r1._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    c1 = r1.cells[0]
    c1.width = Cm(17.4)
    _set_shading(c1, "FFFFFF")
    _set_margins(c1, top=80, bottom=80, left=80, right=80)
    p1 = c1.paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p1.paragraph_format.space_before = Pt(0)
    p1.paragraph_format.space_after = Pt(3 if caption_note else 0)
    p1.add_run().add_picture(io.BytesIO(png_bytes), width=Cm(width_cm))

    if caption_note:
        pn = c1.add_paragraph()
        pn.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pn.paragraph_format.space_before = Pt(0)
        pn.paragraph_format.space_after = Pt(0)
        _style_run(pn.add_run(_clean_text(caption_note, "")), size=7.8, color=_MUTED)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(5)


def _attach_full_bleed_page_bg(paragraph, bg_png_bytes: bytes) -> None:
    """Attach behind-text full-bleed A4 (21.0x29.7cm) floating background consuming zero flow height."""
    run = paragraph.add_run()
    run.add_picture(io.BytesIO(bg_png_bytes), width=Cm(21.0), height=Cm(29.7))
    drawing = run._r.find(qn("w:drawing"))
    if drawing is None:
        return
    inline = drawing.find(qn("wp:inline"))
    if inline is None:
        return

    extent = inline.find(qn("wp:extent"))
    doc_pr = inline.find(qn("wp:docPr"))
    c_nv = inline.find(qn("wp:cNvGraphicFramePr"))
    graphic = inline.find(qn("a:graphic"))

    anchor = parse_xml(
        f'<wp:anchor {nsdecls("wp")} '
        'distT="0" distB="0" distL="0" distR="0" '
        'simplePos="0" relativeHeight="0" '
        'behindDoc="1" locked="0" layoutInCell="0" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        '</wp:anchor>'
    )
    if extent is not None:
        extent.set("cx", "7560000")
        extent.set("cy", "10692000")
        anchor.append(extent)
    anchor.append(parse_xml(f'<wp:effectExtent {nsdecls("wp")} l="0" t="0" r="0" b="0"/>'))
    anchor.append(parse_xml(f'<wp:wrapNone {nsdecls("wp")}/>'))
    if doc_pr is not None:
        doc_pr.set("name", "BookCoverBackground")
        anchor.append(doc_pr)
    if c_nv is not None:
        anchor.append(c_nv)
    if graphic is not None:
        anchor.append(graphic)

    drawing.remove(inline)
    drawing.append(anchor)


def _add_cover_page(
    doc: docx.Document,
    *,
    subject_name: str,
    alert_level: str,
    neg_count: Any,
    dry_run: bool,
    gen_date: str,
    deep_on: bool,
    cover_bg_png: Optional[bytes] = None,
) -> None:
    """Render single-page full-bleed dark-navy book cover with >= 6.5 cm bottom safety margin."""
    p_en = doc.add_paragraph()
    p_en.paragraph_format.space_before = Pt(4)
    p_en.paragraph_format.space_after = Pt(4)
    if cover_bg_png:
        _attach_full_bleed_page_bg(p_en, cover_bg_png)
    _style_run(p_en.add_run("REPUTATION MONITOR & CRISIS RESPONSE  ·  SPECIAL REPORT"), size=8.6, color="86A9D2")

    p_cat = doc.add_paragraph()
    p_cat.paragraph_format.space_before = Pt(0)
    p_cat.paragraph_format.space_after = Pt(0)
    _style_run(p_cat.add_run("企业舆情监测与声誉危机应对 · 专项决策报告"), size=11.5, bold=True, color=_COVER_GOLD_LIGHT)

    p_rule = doc.add_paragraph()
    p_rule.paragraph_format.space_before = Pt(92)
    p_rule.paragraph_format.space_after = Pt(12)
    _style_run(p_rule.add_run("━━━━━━━━"), size=10.5, bold=True, color=_COVER_GOLD)

    p_main = doc.add_paragraph()
    p_main.paragraph_format.space_before = Pt(0)
    p_main.paragraph_format.space_after = Pt(10)
    p_main.paragraph_format.line_spacing = 1.18
    title_sz = 26.5 if len(subject_name) <= 15 else (22.5 if len(subject_name) <= 22 else 19.0)
    _style_run(p_main.add_run(subject_name), size=title_sz, bold=True, color="FFFFFF")

    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(14)
    _style_run(p_sub.add_run("舆情声誉危机应对与负面核查专报"), size=15.5, bold=True, color="D6E7FA")

    pillars = ["负面原值单列预警", "敏感议题与转载放大", "媒体来源与传播脉络"]
    if deep_on:
        pillars.append("司法监管实锤核验")
    p_pil = doc.add_paragraph()
    p_pil.paragraph_format.space_before = Pt(0)
    p_pil.paragraph_format.space_after = Pt(8)
    _style_run(p_pil.add_run("   ｜   ".join(pillars)), size=10.0, bold=True, color=_COVER_GOLD_LIGHT)

    p_role = doc.add_paragraph()
    p_role.paragraph_format.space_before = Pt(0)
    p_role.paragraph_format.space_after = Pt(0)
    _style_run(p_role.add_run(f"预警评级：{_clean_text(alert_level, '-')}  ｜  负面单列计数：{neg_count}"), size=9.8, color="94B6DA")

    gap_pt = 128 if len(subject_name) <= 15 else (98 if len(subject_name) <= 26 else 74)
    p_gap = doc.add_paragraph()
    p_gap.paragraph_format.space_before = Pt(gap_pt)
    p_gap.paragraph_format.space_after = Pt(0)
    p_gap.paragraph_format.line_spacing = Pt(1)
    p_gap.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY

    status_lbl = "离线样例演练数据" if dry_run else "公开新闻媒体与企业风控公示实采"
    colophon_rows = [
        ("监测主体", subject_name),
        ("预警评级", _clean_text(alert_level, "-")),
        ("数据形态", status_lbl),
        ("报告日期", gen_date),
    ]
    ftbl = doc.add_table(rows=len(colophon_rows), cols=2)
    ftbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    ftbl.autofit = False
    _set_table_exact_width(ftbl, 9185, (1701, 7484))
    _insert_tbl_borders(
        ftbl._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:left w:val="none"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:right w:val="none"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:insideV w:val="none"/>'
        '</w:tblBorders>',
    )
    for idx, (lk, lv) in enumerate(colophon_rows):
        row = ftbl.rows[idx]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        c0, c1 = row.cells[0], row.cells[1]
        c0.width = Cm(3.0)
        c1.width = Cm(13.2)
        _set_margins(c0, top=62, bottom=62, left=0, right=60)
        _set_margins(c1, top=62, bottom=62, left=40, right=0)
        c0.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        c1.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_before = Pt(0)
        p0.paragraph_format.space_after = Pt(0)
        _style_run(p0.add_run(lk), size=9.2, bold=True, color="8FB2D9")
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_before = Pt(0)
        p1.paragraph_format.space_after = Pt(0)
        _style_run(
            p1.add_run(_clean_text(lv, "-")),
            size=9.5 if idx == 0 else 9.0,
            bold=(idx == 0),
            color="FFFFFF" if idx == 0 else "DCE8F6",
        )

    p_foot = doc.add_paragraph()
    p_foot.paragraph_format.space_before = Pt(10)
    p_foot.paragraph_format.space_after = Pt(0)
    _style_run(
        p_foot.add_run("本专报严格保留原始负面舆情计数（绝不以正面声量净额抵消），供公关危机应对、法务与风控研判参考。"),
        size=8.0,
        color="6D8FB8",
    )


def _add_executive_summary_page(
    doc: docx.Document,
    *,
    subject_name: str,
    kpi_tiles: Sequence[Tuple[str, str, str]],
    exec_cards: Sequence[Mapping[str, str]],
    toc_titles: Sequence[str],
    alert_level: str,
) -> None:
    """Render Page 2 Executive Summary: 4-KPI Strip + 2x2 Verdict Cards + Chapter Directory."""
    _add_section_heading(
        doc,
        "执行摘要与报告导览",
        "提炼负面声量核心基线、危机拐点与司法实锤核验研判及全报告章节导览，便于管理层与公关快速响应。",
    )

    ktbl = doc.add_table(rows=1, cols=4)
    ktbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    ktbl.autofit = False
    _set_box_borders(ktbl, border_color="CBD5E1", sz=6)
    krow = ktbl.rows[0]
    krow._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    for idx, (lbl, val, hint) in enumerate(kpi_tiles[:4]):
        c = krow.cells[idx]
        c.width = Cm(4.35)
        _set_shading(c, _PANEL_BG)
        _set_margins(c, top=80, bottom=80, left=88, right=82)
        pl = c.paragraphs[0]
        pl.paragraph_format.space_before = Pt(0)
        pl.paragraph_format.space_after = Pt(2)
        _style_run(pl.add_run(_clean_text(lbl, "-")), size=8.0, bold=True, color=_MUTED)
        pv = c.add_paragraph()
        pv.paragraph_format.space_before = Pt(0)
        pv.paragraph_format.space_after = Pt(2)
        _style_run(pv.add_run(_clean_text(val, "-")), size=11.0, bold=True, color=_NAVY)
        ph = c.add_paragraph()
        ph.paragraph_format.space_before = Pt(0)
        ph.paragraph_format.space_after = Pt(0)
        _style_run(ph.add_run(_clean_text(hint, "")), size=7.4, color=_MUTED)

    sp2 = doc.add_paragraph()
    sp2.paragraph_format.space_before = Pt(0)
    sp2.paragraph_format.space_after = Pt(6)

    p_hdr = doc.add_paragraph()
    p_hdr.paragraph_format.space_before = Pt(2)
    p_hdr.paragraph_format.space_after = Pt(5)
    p_hdr.paragraph_format.keep_with_next = True
    _style_run(p_hdr.add_run("核心舆情研判摘要"), size=10.8, bold=True, color=_NAVY)

    cards_list = list(exec_cards or [])[:4]
    if cards_list:
        n_rows = (len(cards_list) + 1) // 2
        ctbl = doc.add_table(rows=n_rows, cols=2)
        ctbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        ctbl.autofit = False
        _set_box_borders(ctbl, border_color="CBD5E1", sz=6)
        for idx, card in enumerate(cards_list):
            r_i, c_i = divmod(idx, 2)
            row = ctbl.rows[r_i]
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            cell = row.cells[c_i]
            cell.width = Cm(8.7)
            tone = str(card.get("tone") or "navy")
            accent_hex, _ = _TONE_STYLE.get(tone, (_NAVY, _LIGHT_BG))
            _set_cell_borders(
                cell,
                top=(accent_hex, 12),
                left=("CBD5E1", 4),
                right=("CBD5E1", 4),
                bottom=("CBD5E1", 4),
            )
            _set_shading(cell, "FFFFFF")
            _set_margins(cell, top=80, bottom=80, left=100, right=96)
            ptag = cell.paragraphs[0]
            ptag.paragraph_format.space_before = Pt(0)
            ptag.paragraph_format.space_after = Pt(3)
            _style_run(ptag.add_run(f"【{_clean_text(card.get('tag'), '核心研判')}】 "), size=8.4, bold=True, color=accent_hex)
            _style_run(ptag.add_run(_clean_text(card.get("title"), "-")), size=9.0, bold=True, color=_INK)
            body_txt = _clean_text(card.get("body"), "-")
            if len(body_txt) > 210:
                body_txt = body_txt[:209].rstrip("，、；") + "…"
            pbody = cell.add_paragraph()
            pbody.paragraph_format.space_before = Pt(0)
            pbody.paragraph_format.space_after = Pt(0)
            _add_highlighted_runs(pbody, body_txt, base_size=8.3, base_color=_SLATE)
        if len(cards_list) % 2 == 1:
            empty_c = ctbl.rows[n_rows - 1].cells[1]
            empty_c.width = Cm(8.7)
            _set_shading(empty_c, _PANEL_BG)
            empty_c.paragraphs[0].paragraph_format.space_after = Pt(0)

    sp3 = doc.add_paragraph()
    sp3.paragraph_format.space_before = Pt(0)
    sp3.paragraph_format.space_after = Pt(8)

    p_toc = doc.add_paragraph()
    p_toc.paragraph_format.space_before = Pt(2)
    p_toc.paragraph_format.space_after = Pt(5)
    p_toc.paragraph_format.keep_with_next = True
    _style_run(p_toc.add_run("报告章节目录"), size=10.8, bold=True, color=_NAVY)

    labeled_toc = [f"{_CN_NUMS[i]}、{t}" for i, t in enumerate(toc_titles[:10])]
    half = (len(labeled_toc) + 1) // 2
    toc_tbl = doc.add_table(rows=half, cols=2)
    toc_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    toc_tbl.autofit = False
    _set_table_borders(toc_tbl, inner_color="E2E8F0")
    for r_i in range(half):
        row = toc_tbl.rows[r_i]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = _PANEL_BG if r_i % 2 == 0 else "FFFFFF"
        for col_i, item_idx in enumerate((r_i, r_i + half)):
            c = row.cells[col_i]
            c.width = Cm(8.7)
            _set_shading(c, bg)
            _set_margins(c, top=62, bottom=62, left=100, right=92)
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            if item_idx < len(labeled_toc):
                _style_run(p.add_run(labeled_toc[item_idx]), size=8.8, bold=True, color=_NAVY)
            else:
                _style_run(p.add_run(""), size=8.8, color=_MUTED)

    sp4 = doc.add_paragraph()
    sp4.paragraph_format.space_before = Pt(6)
    sp4.paragraph_format.space_after = Pt(0)
    _style_run(sp4.add_run("阅读提示："), size=8.3, bold=True, color=_NAVY)
    _style_run(
        sp4.add_run(
            f"本专报针对「{subject_name}」（预警状态：{_clean_text(alert_level, '-')}）编撰，完整保留全部高清情感、月度走势与媒体分布图谱及负面明细清单，可直接用于公关危机应对与风控会商。"
        ),
        size=8.3,
        color=_MUTED,
    )
    doc.add_page_break()


def build_news_crisis_docx(
    payload: Mapping[str, Any],
    output_path: str | pathlib.Path,
    *,
    cockpit_html: Optional[str] = None,
) -> pathlib.Path:
    """Write News Sentiment Exposure, Crisis Forensics & Opt-In Judicial Corroboration Brief (.docx)."""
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

    subject_name = _clean_text(model.get("subject_name") or (payload.get("subject") or {}).get("enterprise"), "目标企业")
    gen_date = str(ds.get("generated_at") or model.get("generated_at") or "")[:10] or "-"
    alert_level = _clean_text(model.get("alert_level"), "-")
    counts = model.get("counts") or {}
    fk = forensics.get("summary_kpis") or {}
    corr = forensics.get("risk_corroboration") or {}

    # Extract all pre-rendered SVGs from monitor HTML & batch-rasterize with cover bg in ONE Playwright call
    html_src = cockpit_html if cockpit_html is not None else render_news_monitor_html(payload)
    extracted_charts = _extract_labeled_svgs(html_src)
    raster_jobs: List[Tuple[str, str, int]] = [("_cover_bg", _build_cover_bg_svg(), 840)]
    for key, _, svg, width_px in extracted_charts:
        raster_jobs.append((key, svg, width_px))
    png_by_key = _rasterize_svgs_to_png_bytes(raster_jobs)

    placed_chart_keys: set[str] = set()

    def _find_chart(keywords: Sequence[str]) -> Optional[Tuple[str, str]]:
        for key, title, _, _ in extracted_charts:
            if key in placed_chart_keys:
                continue
            if any(kw in title for kw in keywords):
                placed_chart_keys.add(key)
                return key, title
        return None

    caliber_obj = _extract_caliber(payload)
    hyg_obj = _extract_hygiene_summary(payload)
    exec_cards = _extract_exec_cards(payload)

    kpi_tiles = [
        ("负面舆情单列计数", f"{counts.get('neg', 0)} 条", f"正面 {counts.get('pos', 0)} · 中性 {counts.get('neu', 0)}"),
        ("负面转载放大倍数", str(fk.get("reprint_amplification", "-")), f"负面聚类 {fk.get('neg_clusters', 0)} 组"),
        ("月度危机拐点", f"{fk.get('spike_months', 0)} 个月", f"首敏感议题：{fk.get('top_sensitive_topic', '-')}"),
        ("司法/监管实锤核验" if deep_on else "媒体覆盖来源", _clean_text(corr.get("verdict"), "-") if deep_on else f"{len(model.get('news_sources') or [])} 家", "舆情与司法实锤对照" if deep_on else "样本监测覆盖媒体数"),
    ]

    toc_titles = [
        "口径与边界及数据问题处理",
        "负面声量严守与情感走势图谱",
        "负面舆情优先核查与敏感议题拆解",
        "传播渠道、共现关联实体与应对口径",
    ]
    if deep_on:
        toc_titles.append("司法与监管实锤交叉核验")
    toc_titles.append("指标口径与专业术语注释")

    doc = docx.Document()
    sec_cover = doc.sections[0]
    sec_cover.page_width = Cm(21.0)
    sec_cover.page_height = Cm(29.7)
    sec_cover.top_margin = Cm(1.8)
    sec_cover.bottom_margin = Cm(1.8)
    sec_cover.left_margin = Cm(2.4)
    sec_cover.right_margin = Cm(2.4)
    sec_cover.header_distance = Cm(0.8)
    sec_cover.footer_distance = Cm(0.8)

    _add_cover_page(
        doc,
        subject_name=subject_name,
        alert_level=alert_level,
        neg_count=counts.get("neg", 0),
        dry_run=dry_run,
        gen_date=gen_date,
        deep_on=deep_on,
        cover_bg_png=png_by_key.get("_cover_bg"),
    )

    sec_body = doc.add_section(WD_SECTION.NEW_PAGE)
    sec_break_p = doc.paragraphs[-1]
    sec_break_p.paragraph_format.space_before = Pt(0)
    sec_break_p.paragraph_format.space_after = Pt(0)
    sec_break_p.paragraph_format.line_spacing = Pt(1)
    sec_break_p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY

    sec_body.page_width = Cm(21.0)
    sec_body.page_height = Cm(29.7)
    sec_body.top_margin = Cm(1.8)
    sec_body.bottom_margin = Cm(1.8)
    sec_body.left_margin = Cm(1.8)
    sec_body.right_margin = Cm(1.8)
    sec_body.header_distance = Cm(0.9)
    sec_body.footer_distance = Cm(0.9)
    sec_body.different_first_page_header_footer = False
    sec_body.header.is_linked_to_previous = False
    sec_body.footer.is_linked_to_previous = False

    hdr_p = sec_body.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _style_run(hdr_p.add_run(f"舆情声誉危机应对与核查专报 · {subject_name}"), size=8.0, color=_MUTED)

    ftr_p = sec_body.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _style_run(ftr_p.add_run(f"企业舆情监测与危机应对专报 ｜ {subject_name} ｜ 生成日期：{gen_date}"), size=7.8, color=_MUTED)

    _add_executive_summary_page(
        doc,
        subject_name=subject_name,
        kpi_tiles=kpi_tiles,
        exec_cards=exec_cards,
        toc_titles=toc_titles,
        alert_level=alert_level,
    )

    sec_idx = 0
    fig_idx = 0

    def _sec(title: str, subtitle: str = "") -> None:
        nonlocal sec_idx
        num = _CN_NUMS[sec_idx] if sec_idx < len(_CN_NUMS) else str(sec_idx + 1)
        sec_idx += 1
        _add_section_heading(doc, f"{num}、{title}", subtitle)

    def _embed_chart(match: Optional[Tuple[str, str]], caption_note: str = "") -> None:
        nonlocal fig_idx
        if not match:
            return
        k, t = match
        if k not in png_by_key:
            return
        fig_idx += 1
        _add_figure_block(doc, f"图 {fig_idx}：{t}", png_by_key[k], width_cm=16.2, caption_note=caption_note)

    # Section 1: 口径与边界及数据问题处理
    _sec("口径与边界及数据问题处理", "明确监测数据范围、公开媒体参考依据与同题转载归并处理方式。")
    neg_n = int(counts.get("neg") or 0)
    _add_callout(
        doc,
        f"预警判定：{alert_level}  ｜  负面舆情单列计数：{neg_n} 条",
        [
            "严守负面声量底线：绝不使用正面舆情数量净额抵消或平滑负面声誉记录。",
            *(list(model.get("disclosures") or [])[:2]),
        ],
        bg_hex=_RED_BG if neg_n > 0 else _LIGHT_BG,
        border_hex="DC2626" if neg_n > 0 else _NAVY,
    )
    _add_styled_table(
        doc,
        ["口径与边界维度", "说明"],
        [
            ["数据范围", caliber_obj.get("data_scope", "-")],
            ["参考依据", caliber_obj.get("reference_basis", "-")],
            ["需要注意的点", caliber_obj.get("attention_text", "-")],
        ],
        [3.4, 14.0],
        highlight_cols={1},
    )
    _add_sub_heading(doc, "数据问题发现以及处理方式")
    hyg_rows = [
        [it.get("问题类型", "数据核查"), it.get("发现情况", "-"), it.get("处理方式", "-")]
        for it in (hyg_obj.get("findings") or [])
    ]
    _add_styled_table(doc, ["核查项", "发现情况", "处理方式"], hyg_rows, [3.2, 7.1, 7.1], highlight_cols={1, 2})

    # Section 2: 负面声量严守与情感走势图谱
    _sec("负面声量严守与情感走势图谱", "负面原值严格单列统计，并结合月度走势与情感构成定位声誉波动拐点。")
    overview_rows = [[k["label"], k["value"], k["hint"]] for k in (model.get("kpis") or [])]
    overview_rows.append([
        "负面转载放大 / 危机拐点",
        f"{fk.get('reprint_amplification', '-')} / {fk.get('spike_months', 0)} 个月",
        f"首敏感议题：{fk.get('top_sensitive_topic', '-')}；{(forensics.get('volatility') or {}).get('status', '')}",
    ])
    if deep_on:
        overview_rows.append(["司法/监管实锤核验", corr.get("verdict", "-"), corr.get("summary", "")])
    _add_styled_table(doc, ["监控指标", "当前值", "口径与边界备注"], overview_rows, [4.2, 3.6, 9.6], highlight_cols={1, 2})

    _embed_chart(_find_chart(["情感构成", "情感"]), "说明：各类情感原值分别统计，正面声量不与负面声量做净额抵消。")
    _embed_chart(_find_chart(["月度走势", "走势"]), "说明：按月度对比负面与正面报道声量走势，识别危机爆发拐点。")

    # Section 3: 负面舆情优先核查与敏感议题拆解
    _sec("负面舆情优先核查与敏感议题拆解", "请公关与法务团队按条目核实涉事媒体链接与同题转载源头。")
    _embed_chart(_find_chart(["敏感议题", "热点议题"]), "说明：展示各敏感风险议题的负面报道分布，辅助排定优先响应顺序。")

    neg_or_recent = (model.get("negative_rows") or [])[:15] or (model.get("news_rows") or [])[:12]
    _add_styled_table(
        doc,
        ["新闻标题", "媒体来源", "发布时间", "情感", "内容摘要"],
        [[r.get("title"), r.get("source"), r.get("pub_time"), r.get("sentiment"), r.get("summary")] for r in neg_or_recent],
        [4.8, 2.5, 2.2, 1.5, 6.4],
        neg_col=3,
        empty_note="当前维度未返回可核查报道条目（不推断声誉无瑕疵，请核对检索过滤条件）。",
    )
    if forensics.get("topic_taxonomy"):
        _add_sub_heading(doc, "敏感议题分类统计矩阵")
        _add_styled_table(
            doc,
            ["敏感议题分类", "样本报道数", "负面报道数", "负面占比参考"],
            [[t["topic"], t["total_count"], t["negative_count"], t["neg_ratio_display"]] for t in forensics["topic_taxonomy"]],
            [5.6, 3.4, 3.4, 5.0],
            highlight_cols={2, 3},
        )

    # Section 4: 传播渠道、共现关联实体与应对口径
    _sec("传播渠道、共现关联实体与应对口径", "共现不等于控股/供应证实，同题转载需追溯首发媒体。")
    _embed_chart(_find_chart(["媒体来源", "覆盖度"]), "说明：识别高频报道与扩散传播渠道，辅助精准媒体沟通与澄清。")
    for key, title, _, _ in extracted_charts:
        if key not in placed_chart_keys:
            placed_chart_keys.add(key)
            _embed_chart((key, title))

    _add_styled_table(
        doc,
        ["结构化洞察维度", "事实依据", "危机公关与核查建议"],
        [[i.get("feature", "-"), i.get("evidence", "-"), i.get("interpretation", "-")] for i in (model.get("insights") or [])],
        [3.6, 6.6, 7.2],
        highlight_cols={1, 2},
        empty_note="当前样本未生成额外结构化洞察条目。",
    )

    # Section 5 (Opt-in): 司法与监管实锤交叉核验
    if deep_on:
        _sec(
            "司法与监管实锤交叉核验（舆论噪音 vs 司法实锤）",
            f"核验结论：{_clean_text(corr.get('verdict'), '-')} — {_clean_text(corr.get('summary'), '')}",
        )
        _add_styled_table(
            doc,
            ["风控核验维度", "司法与监管检出事实", "与舆情侧交叉比对"],
            [[m["dimension"], m["risk_fact"], m["news_cross_check"]] for m in (corr.get("matrix") or [])],
            [4.2, 6.4, 6.8],
            highlight_cols={1, 2},
            empty_note="已完成司法与监管交叉核验，暂未检出对照记录。",
        )

    # Last Section: 指标口径与专业术语注释
    _sec("指标口径与专业术语注释", "对本专报涉及的舆情统计口径、去重归并及核验逻辑做统一说明。")
    _add_styled_table(
        doc,
        ["专业术语", "口径定义与业务解读"],
        [[term, defn] for term, defn in DOMAIN_GLOSSARY],
        [4.2, 13.2],
        highlight_cols={1},
        cell_pad_v=40,
    )

    out = pathlib.Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out
