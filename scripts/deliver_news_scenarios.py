#!/usr/bin/env python3
"""Bespoke V2 multi-format deliverables for `compare` and `risk_verify` scenarios in news-skill.

Generates four synchronized outputs per scenario using institutional tokens,
offline ECharts SVG pre-rendering (Node.js) and batched Playwright 2x Retina DOCX charts:
  1. Single Flagship Dual-Mode HTML (Interactive Board + native @media print A4/PDF)
  2. Multi-sheet Excel Workbook (.xlsx, 5 sheets)
  3. Editable Word Report (.docx) with full-bleed dark-navy cover & 2x Retina charts
  4. Executive IM Markdown Brief (.md)
"""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.shared import Cm, Pt
import openpyxl

import risk_time_split as rts
from deliver_news_crisis_docx import (
    _LIGHT_BG,
    _MUTED,
    _NAVY,
    _RED_BG,
    _TONE_STYLE,
    _add_callout,
    _add_cover_page,
    _add_executive_summary_page,
    _add_figure_block,
    _add_section_heading,
    _add_styled_table,
    _add_sub_heading,
    _build_cover_bg_svg,
    _clean_text,
    _extract_labeled_svgs,
    _rasterize_svgs_to_png_bytes,
    _style_run,
)
from deliver_news_workbook import _SEC_FONT, _banner, _table
from news_scenarios import get_scenario_meta, resolve_scenario_mode
from static_charts import embed_static_charts
from v2_visual_kit import (
    NEWS_RECORD_LIMIT,
    V2_ENHANCE_CSS,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)

_CN_NUMS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]

_SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "compare": [
        ("负面报道数单独统计", "所有对标品牌的负面舆情计数均按原始情感标签单列揭示，绝不以正面声量抵消或平滑处理。"),
        ("近12个月负面占比（推算）", "基于各品牌逐月正向与负面报道聚合序列，按当月负面/(正面+负面)推算的月度负面压力走势。"),
        ("同题转载归并与放大倍数", "自动归并多媒转发的同一标题报道并保留精确传播计数，放大倍数 = 含转载总声量 / 独立标题数。"),
        ("敏感议题聚类", "按司法诉讼与执行、质量安全与召回、环保合规与处罚、人事高管变动、融资债务与资金链、经营合作与市场竞争等维度横向统计独立负面篇数。"),
        ("公开记录的统计时段", "以近12个月为统计窗口，分别列出当前仍有效或近期新增的司法与监管记录，以及12个月前的历史记录。"),
        ("涉诉规模与企业体量边界", "解读涉诉量时，可查阅案由和当事人角色，区分主动维权、商事纠纷与执行事项。"),
    ],
    "risk_verify": [
        ("有当前或近期同类记录", f"近12个月的报道提及目标企业，另查到该企业当前存续或近12个月内的同类记录。{NEWS_RECORD_LIMIT}"),
        ("同期有一般涉诉记录", "目标企业在同一统计时段有开庭公告、裁判文书或法院公告。可结合文书核对案由和当事人角色。"),
        ("历史报道参考", "报道发表于12个月前，供查阅事项背景。公开记录的处理结果以原文为准。"),
        ("未见同类记录或仅提及", "在本次查询范围内未找到同类记录，或报道仅提及该企业、涉及其他主体或属于行业与市场资讯。"),
        ("统计时段", "近期指报告日前12个月。尚未移出的经营异常记录按当前存续列示。"),
        ("多页负面专项切片", "在综合舆情流之外专门按负面情感标签执行多页拉取并去重归并，确保高总量企业的负面报道不被近期中性资讯淹没。"),
    ],
}

_SCENARIO_JS = r"""
function filterScenTable(inputId, bodyId, sel1Id, sel1Col, sel2Id, sel2Col){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var v1 = (sel1Id && document.getElementById(sel1Id)) ? document.getElementById(sel1Id).value : '';
  var v2 = (sel2Id && document.getElementById(sel2Id)) ? document.getElementById(sel2Id).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || v1 || v2);
  var shown = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var ok1 = !v1 || (tr.children[sel1Col] && tr.children[sel1Col].textContent.trim().indexOf(v1) >= 0);
    var ok2 = !v2 || (tr.children[sel2Col] && tr.children[sel2Col].textContent.trim().indexOf(v2) >= 0);
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && ok1 && ok2 && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' 条';
}

function toggleScenFold(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var open = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', open ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', open ? '1' : '0');
    tr.style.display = open ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '25';
  btn.textContent = open ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row') && window.getComputedStyle(tr).display !== 'none') vis++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' 条';
}

function exportScenCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(c){
      cols.push('"' + (c.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""') + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var insts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var opt = handaasChartOption(JSON.parse(c.getAttribute('data-spec') || 'null'));
      if(!opt) return;
      var ch = echarts.init(c);
      ch.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      insts.push(ch);
    }catch(e){}
  });
  if(insts.length){
    window.addEventListener('resize', function(){ insts.forEach(function(ch){ try{ ch.resize(); }catch(e){} }); });
  }
})();
"""


def _esc(val: Any) -> str:
    return html.escape("" if val is None else sanitize_scope_copy(val), quote=True)


def _sec_head(num: str, title: str, sub: str = "", badge: str = "") -> str:
    sub_html = f'<p class="bv-sec-sub">{_esc(sub)}</p>' if sub else ""
    badge_html = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{sub_html}'
        f'</div>{badge_html}</div>'
    )


def _chart_card(title: str, subtitle: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _render_caliber_section(num: str, cf: Mapping[str, Any]) -> str:
    pts = [str(p) for p in (cf.get("attention_points") or []) if str(p).strip()]
    attn_cards = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(pts, start=1)
    )
    return (
        '<section class="v2-sec" id="v2-caliber">'
        + _sec_head(num, "口径与边界", "明确本次分析的数据范围、公开参考依据以及阅读与使用边界。", "数据范围 · 参考依据 · 注意事项")
        + '<div class="bv-bento-caliber">'
        + '<div class="bv-cal-top">'
        + f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope", "-"))}</div></div>'
        + f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis", "-"))}</div></div>'
        + '</div>'
        + f'<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div><div class="bv-attn-grid">{attn_cards}</div></div>'
        + '</div></section>'
    )


def _render_hygiene_section(num: str, hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_records") or 0)
    cln_c = int(hyg.get("clean_records") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or 0)
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始采集记录</div><div class="bv-fval">{raw_c} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c} 篇</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">同题转载归并</div><div class="bv-fval">{ded_c} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">格式异常校准</div><div class="bv-fval">{ano_c} 处</div></div>'
        '</div>'
    )
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(it.get("问题类型", "数据核查"))}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(it.get("发现情况", "-"))}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(it.get("处理方式", "-"))}</div>'
        '</article>'
        for it in (hyg.get("findings_and_actions") or [])
    )
    return (
        '<section class="v2-sec" id="v2-issues">'
        + _sec_head(num, "数据问题发现以及处理方式", str(hyg.get("summary_text") or ""), "透明披露 · 自动净化")
        + funnel
        + f'<div class="bv-issue-grid">{cards}</div>'
        + '</section>'
    )


def _render_exec_strip(cards: Sequence[Mapping[str, Any]], gen_date: str, pill_title: str) -> str:
    items = "".join(
        f'<article class="exec-card tone-{_esc(c.get("tone") or "navy")}">'
        f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag") or "主要发现")}</span>'
        f'<strong class="exec-title">{_esc(c.get("title") or "-")}</strong></div>'
        f'<div class="exec-body">{highlight_conclusion_html(c.get("body") or "-")}</div>'
        '</article>'
        for c in list(cards)[:4]
    )
    return (
        '<section class="exec-strip" id="v2-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(pill_title)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)} ｜ 多维交叉核验</span>'
        '</div>'
        f'<div class="exec-grid">{items}</div>'
        '</section>'
    )


def _render_glossary_section(glossary: Sequence[Tuple[str, str]], footer_txt: str) -> str:
    items = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(t)}</div><div class="bv-gloss-def">{_esc(d)}</div></div>'
        for t, d in glossary
    )
    return (
        '<section class="v2-sec" id="v2-glossary">'
        + _sec_head("注释", "指标口径与术语", "说明报道如何归类、公开记录覆盖哪些时段。", "阅读说明与术语表")
        + f'<div class="bv-gloss-grid">{items}</div>'
        + '</section>'
        + f'<footer class="v2-print-footer">{_esc(footer_txt)}</footer>'
    )


def _html_shell(
    *,
    title: str,
    subject_name: str,
    hero_pill: str,
    hero_sub: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块直达"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted,#64748b);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>
:root {{
  --bg:#f4f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
  --navy:#0b3768; --accent:#0284c7; --border:#dbe5f0; --badge:#e8f2fc; --badge-fg:#0b4f94;
}}
body.theme-dark {{
  --bg:#09111f; --card:#101c30; --ink:#e2e8f0; --muted:#94a3b8;
  --navy:#1d4ed8; --accent:#38bdf8; --border:#1e304d; --badge:#172b4d; --badge-fg:#93c5fd;
}}
*{{box-sizing:border-box;}}
html{{scroll-behavior:smooth;}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0b3768 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}}
.topbar-row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}}
.topbar h1{{margin:0;font-size:21px;}}
.hero-pill{{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}}
.sub{{font-size:12px;opacity:.9;margin-top:5px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn:hover{{background:rgba(255,255,255,.24);}}
.btn-primary{{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:12px;}}
.kpi{{background:var(--bg);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:12px 14px;}}
.kpi .kl{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .kv{{font-size:20px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}}
body.theme-dark .kpi .kv{{color:var(--accent);}}
.kpi .kh{{font-size:11.5px;color:var(--muted);line-height:1.45;}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:14px;}}
@media (max-width:920px){{.chart-grid{{grid-template-columns:1fr;}}}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:6px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin:-2px 0 8px;}}
.chart-canvas{{width:100%;height:300px;}}
.card-head-row{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin:14px 0 8px;}}
.filter-bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input[type="search"],.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12.5px;}}
.filter-bar input[type="search"]{{min-width:240px;}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;font-weight:600;white-space:nowrap;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tbody tr:nth-child(even){{background:rgba(148,163,184,.05);}}
.num-col{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-risk{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-muted{{display:inline-block;padding:2px 8px;border-radius:999px;background:#e2e8f0;color:#334155;font-size:11px;font-weight:700;white-space:nowrap;}}
.exec-card.tone-risk{{border-left-color:#dc2626;}}
.exec-card.tone-risk .exec-tag{{background:#fee2e2;color:#b91c1c;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
{V2_ENHANCE_CSS}
@media print{{
  .btn-mini,.filter-bar,.actions,.v2-quicknav{{display:none !important;}}
  .chart-grid{{grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:10px !important;}}
  .chart-frame{{height:240px !important;}}
  .row-extra{{display:none !important;}}
}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-row">
      <h1>{_esc(subject_name)} · {_esc(title)}</h1>
      <span class="hero-pill">{_esc(hero_pill)}</span>
    </div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn btn-primary" onclick="window.print()">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
</main>
<script>{vendor_js}</script>
<script>{_SCENARIO_JS}</script>
</body>
</html>"""
    if 'class="chart-canvas"' in doc:
        return embed_static_charts(doc, vendor_path)
    return doc


# --------------------------------------------------------------------------- #
# 1A. HTML Renderer — Multi-Brand Compare (`compare`)
# --------------------------------------------------------------------------- #

def render_compare_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("brand_compare") or {}
    brands: List[Dict[str, Any]] = list(m.get("brands") or [])
    topics: List[Dict[str, Any]] = list(m.get("topic_matrix") or [])
    top_media: List[Dict[str, Any]] = list(m.get("top_media") or [])
    ledger: List[Dict[str, Any]] = list(m.get("negative_ledger") or [])
    charts = m.get("charts") or {}
    kpis = m.get("kpis") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or (payload.get("subject") or {}).get("enterprise") or "多品牌舆情对标")

    blocks: List[str] = []
    blocks.append(_render_exec_strip(m.get("executive_highlights") or [], gen_date, "多品牌报道与公开记录对照"))
    blocks.append(_render_caliber_section("01", m.get("caliber_formal") or {}))
    blocks.append(_render_hygiene_section("02", m.get("data_hygiene") or {}))

    # 03: Volume, Sentiment Structure & 12m Trend
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="kl">横向对标品牌</div><div class="kv">{kpis.get("brand_count", len(brands))} 家</div><div class="kh">{_esc(sname)}</div></div>'
        f'<div class="kpi"><div class="kl">全量舆情声量合计</div><div class="kv">{int(kpis.get("combined_volume") or 0):,} 条</div><div class="kh">正面合计 {int(kpis.get("combined_positive") or 0):,} 条</div></div>'
        f'<div class="kpi"><div class="kl">负面声量合计(原值单列)</div><div class="kv" style="color:#b91c1c;">{int(kpis.get("combined_negative") or 0):,} 条</div><div class="kh">多页独立负面样本 {kpis.get("sample_neg_unique", 0)} 篇</div></div>'
        f'<div class="kpi"><div class="kl">当前或近期记录 / 历史样本</div><div class="kv">{kpis.get("cur_redline_total", 0)} / {kpis.get("hist_redline_total", 0)} 条</div><div class="kh">窗口切分点：{_esc(kpis.get("cutoff_date", "-"))}</div></div>'
        '</div>'
    )
    brand_trs = "".join(
        f'<tr><td><strong>{_esc(b["name"])}</strong><div style="font-size:11px;color:var(--muted);">简称：{_esc(b["short_name"])}</div></td>'
        f'<td class="num-col">{b["total_volume"]:,}</td>'
        f'<td class="num-col" style="color:#047857;">{b["pos_count"]:,} <span style="font-size:11px;color:var(--muted);">(约 {b["pos_ratio_pct"]:.2f}%)</span></td>'
        f'<td class="num-col" style="color:#b91c1c;">{b["neg_count"]:,} <span style="font-size:11px;color:var(--muted);">(约 {b["neg_ratio_pct"]:.2f}%)</span></td>'
        f'<td class="num-col">{b["neu_count"]:,}</td>'
        f'<td><span class="badge">{_esc(b["pos_neg_ratio"])}</span></td>'
        f'<td class="num-col">{b["trend_12m_pos"]} / {b["trend_12m_neg"]} <span style="font-size:11px;color:var(--muted);">(约 {b["trend_12m_neg_pct"]:.1f}%)</span></td>'
        f'<td>{_esc(b["top_neg_topic"])}（{b["reprint_amp"]:.2f}x）</td></tr>'
        for b in brands
    ) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">暂无品牌对标数据。</td></tr>'

    charts_03 = (
        '<div class="chart-grid">'
        + _chart_card("多品牌近12个月公开媒体声量走势", "按对齐月度统计正面+负面声量波动", charts.get("monthly_volume_line") or {})
        + _chart_card("多品牌近12个月月度负面占比走势（%）", "按月推算负面/(正面+负面)占比，负面原值未冲抵", charts.get("monthly_neg_ratio_line") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="v2-sec" id="sec-trend">'
        + _sec_head("03", "多品牌声量规模、情感结构与12个月走势对标", "正面与负面原值严格分列，横向对比声量体量与月度负面波动节奏。", "全量统计 · 12月走势")
        + kpi_html
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">品牌舆情核心指标对照表</div>'
        + f'<button class="btn-mini" onclick="exportScenCsv(\'cmpBrandTbl\',\'多品牌舆情对照_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="cmpBrandTbl"><thead><tr><th>对标品牌</th><th>全量声量</th><th>正面舆情(约占比)</th><th>负面舆情(约占比)</th><th>中性舆情</th><th>正负比</th><th>近12月正/负(负面率)</th><th>首位负面议题(转载倍数)</th></tr></thead>'
        + f'<tbody>{brand_trs}</tbody></table>'
        + charts_03
        + '</section>'
    )

    # 04: Sentiment Breakdown, Negative Topic Clustering & Top Media
    b_headers = "".join(f'<th>{_esc(b["short_name"])}</th>' for b in brands)
    tp_trs = "".join(
        f'<tr><td><strong>{_esc(t["topic"])}</strong></td>'
        + "".join(f'<td class="num-col">{t["per_brand"].get(b["short_name"], 0)}</td>' for b in brands)
        + f'<td class="num-col"><strong>{t["total"]}</strong></td></tr>'
        for t in topics
    ) or f'<tr class="empty-row"><td colspan="{len(brands) + 2}" style="color:var(--muted);">暂无负面议题聚类记录。</td></tr>'

    med_trs = "".join(
        f'<tr><td><strong>{_esc(md["source"])}</strong></td>'
        + "".join(f'<td class="num-col">{md["per_brand"].get(b["short_name"], 0)}</td>' for b in brands)
        + f'<td class="num-col"><strong>{md["total"]}</strong></td>'
        + f'<td><span class="badge">覆盖 {md["brands_covered"]}/{len(brands)} 品牌</span></td></tr>'
        for md in top_media[:10]
    ) or f'<tr class="empty-row"><td colspan="{len(brands) + 3}" style="color:var(--muted);">暂无高频媒体分布记录。</td></tr>'

    charts_04 = (
        '<div class="chart-grid">'
        + _chart_card("多品牌四类情感总量构成对比", "直观对比各品牌正面、负面、中性总量格局", charts.get("sentiment_bar") or {})
        + _chart_card("多品牌负面敏感议题独立篇数对标", "基于多页负面切片去重归并后的议题分布", charts.get("topic_neg_bar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="v2-sec" id="sec-topics">'
        + _sec_head("04", "负面敏感议题聚类与高频传播媒体矩阵", "定位各品牌负面报道的议题分化与核心共性传播媒体。", "议题聚类 · 媒体穿透")
        + charts_04
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">负面敏感议题横向对标表（去重独立篇数）</div>'
        + f'<button class="btn-mini" onclick="exportScenCsv(\'cmpTopicTbl\',\'多品牌负面议题对标_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + f'<table id="cmpTopicTbl"><thead><tr><th>敏感议题类别</th>{b_headers}<th>合计</th></tr></thead><tbody>{tp_trs}</tbody></table>'
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">核心高频报道媒体分布 Top 10</div>'
        + f'<button class="btn-mini" onclick="exportScenCsv(\'cmpMediaTbl\',\'多品牌高频媒体_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + f'<table id="cmpMediaTbl"><thead><tr><th>媒体来源</th>{b_headers}<th>总报道数</th><th>品牌覆盖度</th></tr></thead><tbody>{med_trs}</tbody></table>'
        + '</section>'
    )

    # 05: Current-12m vs Historical Substantive Risk Backing Comparison
    rk_trs = "".join(
        f'<tr><td><strong>{_esc(b["short_name"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(b["name"])}</div></td>'
        f'<td><span class="pill-{_esc(b["risk"]["backing_tone"])}">{_esc(b["risk"]["backing_tier"])}</span></td>'
        f'<td>失信 {b["risk"]["dishonest"]} / 限高 {b["risk"]["limited"]} / 近12月被执行 <strong>{b["risk"]["enf_current"]}</strong>'
        + (f'（最新 {_esc(b["risk"]["enf_latest_cur"])}）' if b["risk"]["enf_latest_cur"] else '') + '</td>'
        f'<td>历史被执行 {b["risk"]["enf_historical"]}（累计 {b["risk"]["enf_total"]}'
        + (f'，历史最新 {_esc(b["risk"]["enf_latest_hist"])}' if b["risk"]["enf_latest_hist"] else '') + '）</td>'
        f'<td>近12月开庭 {b["risk"]["kt_current"]} / 文书 {b["risk"]["jd_current"]} / 公告 {b["risk"]["ca_current"]}</td>'
        f'<td>处罚 {b["risk"]["pen_current"]}/{b["risk"]["pen_total"]} · 异常 {b["risk"]["anom_current"]}/{b["risk"]["anom_total"]}</td></tr>'
        for b in brands
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无公开记录对标记录。</td></tr>'

    dual_card = rts.render_risk_dual_track_html(m.get("risk_dual_track") or {})
    charts_05 = (
        '<div class="chart-grid">'
        + _chart_card("高频传播媒体声量排行 Top 10", "合并多品牌有效报道样本统计", charts.get("media_hbar") or {})
        + _chart_card("各品牌近期及历史司法与监管记录", "严格区分当前或近12个月内的执行、处罚及异常记录、12个月前的执行、处罚及异常样本与近12月常规涉诉", charts.get("risk_dual_bar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="v2-sec" id="v2-risk-dual">'
        + _sec_head("05", "各品牌当前、近期及历史公开记录", "分别列出各品牌的负面报道及公开司法、行政处罚与经营异常记录。", "当前或近期记录与历史记录")
        + dual_card
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">各品牌司法与监管风险时效分层对照表</div>'
        + f'<button class="btn-mini" onclick="exportScenCsv(\'cmpRiskTbl\',\'多品牌公开记录对标_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="cmpRiskTbl"><thead><tr><th>对标品牌</th><th>时效分层评级</th><th>当前失信、限高及近期执行</th><th>历史(&gt;12月)执行记录</th><th>近12月常规涉诉样本</th><th>处罚(近12月/累计) · 异常</th></tr></thead>'
        + f'<tbody>{rk_trs}</tbody></table>'
        + charts_05
        + '</section>'
    )

    # 06: Negative News Ledger (Filterable + Collapsible + CSV)
    lim = 25
    led_parts: List[str] = []
    for idx, r in enumerate(ledger):
        ec = ' class="row-extra"' if idx >= lim else ""
        tb_cls = "pill-risk" if r["time_bucket"] == "近12个月" else "pill-muted"
        led_parts.append(
            f'<tr{ec}><td><span class="badge">{_esc(r["brand"])}</span></td>'
            f'<td style="white-space:nowrap;"><code>{_esc(r["pub_time"])}</code></td>'
            f'<td><span class="{tb_cls}">{_esc(r["time_bucket"])}</span></td>'
            f'<td>{_esc(r["topic"])}</td>'
            f'<td><strong>{_esc(r["title"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(r["summary"])}</div></td>'
            f'<td>{_esc(r["source"])}</td>'
            f'<td class="num-col">{r["reprint_count"]}</td></tr>'
        )
    led_trs = "".join(led_parts) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">当前样本暂未检出负面报道条目。</td></tr>'
    b_opts = "".join(f'<option value="{_esc(b["short_name"])}">仅看 {_esc(b["short_name"])}</option>' for b in brands)
    t_opts = "".join(f'<option value="{_esc(t["topic"])}">仅看 {_esc(t["topic"])}</option>' for t in topics)
    fold_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(ledger)}" data-limit="{lim}" onclick="toggleScenFold(\'cmpLedBody\',this)">展开全部 {len(ledger)} 条</button>'
        if len(ledger) > lim else ""
    )
    blocks.append(
        '<section class="v2-sec" id="sec-ledger">'
        + _sec_head("06", "多品牌负面舆情精选核查台账", "按近12个月优先置顶，支持按品牌、议题与关键词实时筛选及 CSV 导出。", f"共 {len(ledger)} 篇独立负面")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{fold_btn}<button class="btn-mini" onclick="exportScenCsv(\'cmpLedTbl\',\'多品牌负面舆情台账_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="cmpQ" type="search" placeholder="筛选标题、媒体或摘要关键词..." oninput="filterScenTable(\'cmpQ\',\'cmpLedBody\',\'cmpBrandSel\',0,\'cmpTopicSel\',3)">'
        + f'<select id="cmpBrandSel" onchange="filterScenTable(\'cmpQ\',\'cmpLedBody\',\'cmpBrandSel\',0,\'cmpTopicSel\',3)"><option value="">全部品牌</option>{b_opts}</select>'
        + f'<select id="cmpTopicSel" onchange="filterScenTable(\'cmpQ\',\'cmpLedBody\',\'cmpBrandSel\',0,\'cmpTopicSel\',3)"><option value="">全部议题</option>{t_opts}</select>'
        + f'<span class="cnt-pill" id="cmpLedBody_cnt">当前显示 {min(len(ledger), lim)} 条</span></div>'
        + '<table id="cmpLedTbl"><thead><tr><th>品牌</th><th>发布时间</th><th>时效窗口</th><th>敏感议题</th><th>负面标题与摘要</th><th>来源媒体</th><th>转载数</th></tr></thead>'
        + f'<tbody id="cmpLedBody">{led_trs}</tbody></table>'
        + '</section>'
    )

    blocks.append(_render_glossary_section(_SCENARIO_GLOSSARY["compare"], f"{sname} · 多品牌舆情对标分析（A4 打印排版视图） · 生成日期 {gen_date}"))

    nav = [
        ("#v2-exec", "主要发现"),
        ("#v2-caliber", "口径与边界"),
        ("#v2-issues", "数据清洗"),
        ("#sec-trend", "声量与走势"),
        ("#sec-topics", "议题与媒体"),
        ("#v2-risk-dual", "近期与历史记录"),
        ("#sec-ledger", "负面台账"),
        ("#v2-glossary", "术语注释"),
    ]
    return _html_shell(
        title="各品牌报道数量与公开记录",
        subject_name=sname,
        hero_pill="多品牌横向对标",
        hero_sub=f"生成时间：{gen_date} ｜ 数据形态：{'样例演练' if ds.get('dry_run') else '公开数据实采'} ｜ 对标企业：{'、'.join(m.get('full_names') or [])}",
        nav_links=nav,
        body_html="\n".join(blocks),
    )


# --------------------------------------------------------------------------- #
# 1B. HTML Renderer — Media Negative vs Substantive Risk Verification (`risk_verify`)
# --------------------------------------------------------------------------- #

def render_risk_verify_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("risk_verification") or {}
    ent = str(m.get("enterprise") or (payload.get("subject") or {}).get("enterprise") or "目标企业")
    cnt = m.get("counts") or {}
    ts = m.get("tier_summary") or {}
    rk = m.get("risk_snapshot") or {}
    charts = m.get("charts") or {}
    matrix: List[Dict[str, Any]] = list(m.get("verification_matrix") or [])
    cur_ev: List[Dict[str, Any]] = list(m.get("current_evidence_rows") or [])
    hist_ev: List[Dict[str, Any]] = list(m.get("historical_evidence_rows") or [])
    v_negs: List[Dict[str, Any]] = list(m.get("verified_negatives") or [])
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    blocks: List[str] = []
    blocks.append(_render_exec_strip(m.get("executive_highlights") or [], gen_date, "负面报道与公开记录核查摘要"))
    blocks.append(_render_caliber_section("01", m.get("caliber_formal") or {}))
    blocks.append(_render_hygiene_section("02", m.get("data_hygiene") or {}))

    # 03: Risk Dual Track Card
    dual_inner = rts.render_risk_dual_track_html(m.get("risk_dual_track") or {})
    if not dual_inner:
        dual_inner = (
            '<div style="padding:12px 14px;border-radius:8px;background:#ecfdf5;border-left:4px solid #059669;font-size:12.5px;color:#065f46;">'
            f'窗口切分点：{_esc(m.get("cutoff_date", "-"))} ｜ 当前存续及历史公开司法、行政处罚与经营异常维度均未检出异常记录。</div>'
        )
    blocks.append(
        '<section class="v2-sec" id="v2-risk-dual">'
        + _sec_head("03", "司法与监管记录（当前存续、近12个月新增及历史）", "将近12个月新增及当前在列风险与历史已结陈案彻底分离，确立负面新闻核验的客观事实基准。", "当前或近期记录与历史记录")
        + dual_inner
        + '</section>'
    )

    # 04: KPIs + 4 Charts + 6-Dim Verification Matrix
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="kl">全量负面舆情(原值单列)</div><div class="kv" style="color:#b91c1c;">{cnt.get("neg", 0)} 条</div><div class="kh">占全量 {cnt.get("total", 0):,} 条约 {cnt.get("neg_pct", 0):.2f}%（正面 {cnt.get("pos", 0)}）</div></div>'
        f'<div class="kpi"><div class="kl">有当前或近期同类记录 / 同期有涉诉记录</div><div class="kv" style="color:#b91c1c;">{ts.get("substantiated_current", 0)} / {ts.get("litigation_backed_current", 0)} 篇</div><div class="kh">占核验独立负面约 {ts.get("current_substantiated_pct", 0):.1f}%</div></div>'
        f'<div class="kpi"><div class="kl">未见同类记录或仅提及 / 历史参考</div><div class="kv" style="color:#047857;">{ts.get("pr_noise_or_mislabel", 0)} / {ts.get("historical_reference", 0)} 篇</div><div class="kh">未见同类记录或仅提及的样本占比约 {ts.get("noise_pct", 0):.1f}%</div></div>'
        f'<div class="kpi"><div class="kl">近12月新增被执行 / 处罚 / 异常</div><div class="kv">{rk.get("enf_current", 0)} / {rk.get("pen_current", 0)} / {rk.get("anom_current", 0)}</div><div class="kh">历史被执行 {rk.get("enf_historical", 0)} · 累计 {rk.get("enf_total", 0)} 条</div></div>'
        '</div>'
    )
    charts_04 = (
        '<div class="chart-grid">'
        + _chart_card("负面报道公开记录核对分级分布", "区分有当前或近期同类记录、同期有涉诉记录、历史参考与未见同类记录或仅提及", charts.get("verify_tier_pie") or {})
        + _chart_card("司法与监管风险时效分层对比（样本）", "当前存续/近12个月 vs 历史>12个月/已移出", charts.get("risk_dual_bar") or {})
        + _chart_card("近12个月正面 vs 负面舆情走势", "正面与负面走势严格分列，不净额冲抵", charts.get("monthly_trend_line") or {})
        + _chart_card("负面敏感议题时效拆解（近12月 vs 历史）", "识别各议题中近期发酵与历史陈旧报道占比", charts.get("topic_recency_bar") or {})
        + '</div>'
    )
    mat_trs = "".join(
        f'<tr><td><strong>{_esc(x["dimension"])}</strong></td>'
        f'<td>{_esc(x["media_signal"])}</td>'
        f'<td>{_esc(x["current_fact"])}</td>'
        f'<td>{_esc(x["historical_fact"])}</td>'
        f'<td><span class="pill-{_esc(x["tone"])}">{_esc(x["verdict"])}</span></td></tr>'
        for x in matrix
    ) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂无核验维度数据。</td></tr>'

    blocks.append(
        '<section class="v2-sec" id="sec-matrix">'
        + _sec_head("04", "负面报道与司法、监管记录对照", NEWS_RECORD_LIMIT, _clean_text(m.get("overall_verdict"), "公开记录核对")[:24])
        + kpi_html
        + charts_04
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">六维公开记录对照矩阵</div>'
        + f'<button class="btn-mini" onclick="exportScenCsv(\'rvMatTbl\',\'公开记录对照矩阵_{_esc(ent)}.csv\')">导出 CSV</button></div>'
        + '<table id="rvMatTbl"><thead><tr><th>核验维度</th><th>媒体负面信号</th><th>当前存续或近12个月内的公开记录</th><th>历史 (&gt;12月) 档案参考</th><th>核验定性</th></tr></thead>'
        + f'<tbody>{mat_trs}</tbody></table>'
        + '</section>'
    )

    # 05: Substantive Evidence Archive (Current-12m vs Historical)
    cur_trs = "".join(
        f'<tr><td><span class="{"pill-risk" if r["severity"] == "优先核查" else "pill-warn"}">{_esc(r["bucket"])}</span></td>'
        f'<td><strong>{_esc(r["category"])}</strong></td>'
        f'<td style="white-space:nowrap;"><code>{_esc(r["date"])}</code></td>'
        f'<td>{_esc(r["detail"])}</td>'
        f'<td><span class="{"pill-risk" if r["severity"] == "优先核查" else "pill-warn"}">{_esc(r["severity"])}</span></td></tr>'
        for r in cur_ev[:24]
    ) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">当前存续及近12个月内未检出司法或监管记录样本记录。</td></tr>'

    hist_trs = "".join(
        f'<tr><td><span class="pill-muted">{_esc(r["bucket"])}</span></td>'
        f'<td><strong>{_esc(r["category"])}</strong></td>'
        f'<td style="white-space:nowrap;"><code>{_esc(r["date"])}</code></td>'
        f'<td>{_esc(r["detail"])}</td></tr>'
        for r in hist_ev[:16]
    ) or '<tr class="empty-row"><td colspan="4" style="color:var(--muted);">未检出12个月前历史司法或监管归档样本。</td></tr>'

    blocks.append(
        '<section class="v2-sec" id="sec-evidence">'
        + _sec_head("05", "司法与监管记录证据档案（当前近12月 vs 历史已结）", "列出可供经办人员直接复核的具体立案日期、执行案号与监管文书记录。", f"当前样本 {len(cur_ev)} 条 · 历史样本 {len(hist_ev)} 条")
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">当前存续 / 近12个月实质风险代表样本（优先核验）</div>'
        + f'<button class="btn-mini" onclick="exportScenCsv(\'rvCurEvTbl\',\'当前12月司法与监管记录样本_{_esc(ent)}.csv\')">导出 CSV</button></div>'
        + '<table id="rvCurEvTbl"><thead><tr><th>时效标签</th><th>风险类别</th><th>日期</th><th>案号 / 机关与事由摘要</th><th>风险等级</th></tr></thead>'
        + f'<tbody>{cur_trs}</tbody></table>'
        + '<div class="card-head-row" style="margin-top:16px;"><div class="panel-title" style="margin:0;border:0;padding:0;">历史已结 / 12个月前背景参考样本</div></div>'
        + '<table id="rvHistEvTbl"><thead><tr><th>时效标签</th><th>风险类别</th><th>日期</th><th>案号 / 机关与事由摘要</th></tr></thead>'
        + f'<tbody>{hist_trs}</tbody></table>'
        + '</section>'
    )

    # 06: Per-Article Verified Negative List (Filterable + Collapsible + CSV)
    lim = 25
    tier_pill = {
        "有当前或近期同类记录": "pill-risk",
        "同期有一般涉诉记录": "pill-warn",
        "历史报道参考": "pill-muted",
        "未见同类记录或仅提及": "pill-ok",
    }
    vn_parts: List[str] = []
    for idx, r in enumerate(v_negs):
        ec = ' class="row-extra"' if idx >= lim else ""
        pcls = tier_pill.get(r["verify_tier"], "badge")
        tb_cls = "pill-risk" if r["time_bucket"] == "近12个月" else "pill-muted"
        vn_parts.append(
            f'<tr{ec}><td><span class="{pcls}">{_esc(r["verify_tier"])}</span></td>'
            f'<td style="white-space:nowrap;"><code>{_esc(r["pub_time"])}</code><div style="margin-top:3px;"><span class="{tb_cls}">{_esc(r["time_bucket"])}</span></div></td>'
            f'<td>{_esc(r["topic"])}<div style="font-size:11px;color:var(--muted);">{_esc(r["directness"])}</div></td>'
            f'<td><strong>{_esc(r["title"])}</strong><div style="font-size:11px;color:var(--muted);">来源：{_esc(r["source"])} ｜ 转载 {r["reprint_count"]} 次</div></td>'
            f'<td>{_esc(r["verify_basis"])}</td></tr>'
        )
    vn_trs = "".join(vn_parts) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">当前样本未检索到负面报道条目。</td></tr>'
    fold_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(v_negs)}" data-limit="{lim}" onclick="toggleScenFold(\'rvNegBody\',this)">展开全部 {len(v_negs)} 条</button>'
        if len(v_negs) > lim else ""
    )
    tier_opts = "".join(f'<option value="{t}">仅看 {t}</option>' for t in ("有当前或近期同类记录", "同期有一般涉诉记录", "历史报道参考", "未见同类记录或仅提及"))
    time_opts = '<option value="近12个月">仅看近12个月</option><option value="历史>12月">仅看历史(&gt;12月)</option>'

    blocks.append(
        '<section class="v2-sec" id="sec-neglist">'
        + _sec_head("06", "负面报道清单", "可按分类、时间和关键词筛选。", f"去重后 {len(v_negs)} 篇")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{fold_btn}<button class="btn-mini" onclick="exportScenCsv(\'rvNegTbl\',\'负面报道公开记录核对清单_{_esc(ent)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="rvQ" type="search" placeholder="筛选新闻标题、媒体来源或核验依据..." oninput="filterScenTable(\'rvQ\',\'rvNegBody\',\'rvTierSel\',0,\'rvTimeSel\',1)">'
        + f'<select id="rvTierSel" onchange="filterScenTable(\'rvQ\',\'rvNegBody\',\'rvTierSel\',0,\'rvTimeSel\',1)"><option value="">全部核验分级</option>{tier_opts}</select>'
        + f'<select id="rvTimeSel" onchange="filterScenTable(\'rvQ\',\'rvNegBody\',\'rvTierSel\',0,\'rvTimeSel\',1)"><option value="">全部时效</option>{time_opts}</select>'
        + f'<span class="cnt-pill" id="rvNegBody_cnt">当前显示 {min(len(v_negs), lim)} 条</span></div>'
        + '<table id="rvNegTbl"><thead><tr><th>核验分级</th><th>发布时间/窗口</th><th>议题与指向</th><th>负面报道标题与来源</th><th>司法与监管公开记录对照依据</th></tr></thead>'
        + f'<tbody id="rvNegBody">{vn_trs}</tbody></table>'
        + '</section>'
    )

    blocks.append(_render_glossary_section(_SCENARIO_GLOSSARY["risk_verify"], f"{ent} · 负面报道与公开记录对照报告（A4 打印排版视图） · 生成日期 {gen_date}"))

    nav = [
        ("#v2-exec", "核查概况"),
        ("#v2-caliber", "口径与边界"),
        ("#v2-issues", "数据清洗"),
        ("#v2-risk-dual", "风险时效分层"),
        ("#sec-matrix", "可视化与矩阵"),
        ("#sec-evidence", "司法与监管记录档案"),
        ("#sec-neglist", "负面逐条核验"),
        ("#v2-glossary", "术语注释"),
    ]
    return _html_shell(
        title="负面舆情与司法、监管记录核查看板",
        subject_name=ent,
        hero_pill="公开记录核对 · 报道分类",
        hero_sub=f"生成时间：{gen_date} ｜ 窗口切分点：{m.get('cutoff_date', '-')} ｜ 核验判定：{m.get('overall_verdict', '-')}",
        nav_links=nav,
        body_html="\n".join(blocks),
    )


# --------------------------------------------------------------------------- #
# 2. Multi-Sheet Excel Workbooks (`compare` & `risk_verify`, 5 sheets each)
# --------------------------------------------------------------------------- #

def _append_caliber_sheet(
    wb: openpyxl.Workbook,
    *,
    subject_name: str,
    cf: Mapping[str, Any],
    hyg: Mapping[str, Any],
    glossary: Sequence[Tuple[str, str]],
) -> None:
    ws = wb.create_sheet("口径边界与术语注释")
    r = _banner(ws, 3, f"{subject_name} · 口径与边界、数据问题处理及术语注释", "统一披露数据范围、参考依据、注意事项及清洗处理记录")
    ws.cell(r, 1, "一、口径与边界").font = _SEC_FONT
    r = _table(
        ws, r + 1,
        ["口径维度", "详细说明", "阅读提示"],
        [
            ["数据范围", sanitize_scope_copy(cf.get("data_scope", "-")), "全量聚合与多页样本分层"],
            ["参考依据", sanitize_scope_copy(cf.get("reference_basis", "-")), "公开新闻与司法监管公示"],
            ["需要注意的点", sanitize_scope_copy(cf.get("attention_text", "-")), "结合原文与时效分层核验"],
        ],
        [20, 74, 24],
        wrap_cols={2, 3},
    )
    ws.cell(r, 1, "二、数据问题发现以及处理方式").font = _SEC_FONT
    r = _table(
        ws, r + 1,
        ["问题类型", "发现情况", "处理方式"],
        [[it.get("问题类型", "-"), sanitize_scope_copy(it.get("发现情况", "-")), sanitize_scope_copy(it.get("处理方式", "-"))] for it in (hyg.get("findings_and_actions") or [])],
        [26, 48, 48],
        wrap_cols={2, 3},
    )
    ws.cell(r, 1, "三、指标口径与专业术语注释").font = _SEC_FONT
    _table(ws, r + 1, ["专业术语", "口径定义与业务解读", "适用场景"], [[t, d, "舆情专项分析"] for t, d in glossary], [26, 74, 18], wrap_cols={2})
    ws.freeze_panes = "A5"


def build_compare_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    core = payload.get("core_analysis") or {}
    m = core.get("brand_compare") or {}
    brands: List[Dict[str, Any]] = list(m.get("brands") or [])
    sname = str(m.get("subject_name") or "多品牌舆情对标")

    wb = openpyxl.Workbook()

    # Sheet 1: 品牌声量与情感总览
    ws1 = wb.active
    ws1.title = "品牌声量与情感总览"
    r1 = _banner(ws1, 8, f"{sname} · 多品牌舆情声量与情感结构对标总览", "负面报道数单独统计，衍生占比标注约/推算")
    r1 = _table(
        ws1, r1,
        ["品牌全称", "全量声量", "正面舆情", "负面舆情(单列)", "负面占比(约)", "正负比", "近12月正/负", "首位负面议题"],
        [
            [b["name"], b["total_volume"], b["pos_count"], b["neg_count"], f"约 {b['neg_ratio_pct']:.2f}%", b["pos_neg_ratio"], f"{b['trend_12m_pos']} / {b['trend_12m_neg']}", f"{b['top_neg_topic']} ({b['reprint_amp']:.2f}x)"]
            for b in brands
        ],
        [30, 12, 12, 14, 14, 12, 16, 26],
        center_cols={5, 6, 7},
    )
    ws1.cell(r1, 1, "主要发现").font = _SEC_FONT
    _table(
        ws1, r1 + 1,
        ["核查事项", "结论标题", "核心依据与行动建议"],
        [[c.get("tag", "-"), c.get("title", "-"), sanitize_scope_copy(c.get("body", "-"))] for c in (m.get("executive_highlights") or [])],
        [22, 32, 74],
        wrap_cols={2, 3},
    )
    ws1.freeze_panes = "A5"

    # Sheet 2: 月度走势与高频媒体
    ws2 = wb.create_sheet("月度走势与高频媒体")
    r2 = _banner(ws2, 2 + len(brands) * 2, f"{sname} · 近12个月声量与负面率月度走势及高频媒体", "对齐月度轴统计各品牌正面/负面声量与月度负面率")
    m_hdr = ["月份"] + [f"{b['short_name']}声量(正+负)" for b in brands] + [f"{b['short_name']}负面率(%)" for b in brands]
    m_rows = []
    for mr in (m.get("monthly_rows") or []):
        pb = mr.get("per_brand") or {}
        m_rows.append(
            [mr["month"]]
            + [pb.get(b["short_name"], {}).get("vol", 0) for b in brands]
            + [pb.get(b["short_name"], {}).get("neg_pct", 0.0) for b in brands]
        )
    r2 = _table(ws2, r2, m_hdr, m_rows, [14] + [18] * (len(brands) * 2), center_cols={1})
    ws2.cell(r2, 1, "核心高频报道媒体 Top 12").font = _SEC_FONT
    med_hdr = ["媒体来源"] + [b["short_name"] for b in brands] + ["合计报道数", "覆盖品牌数"]
    med_rows = [[md["source"]] + [md["per_brand"].get(b["short_name"], 0) for b in brands] + [md["total"], md["brands_covered"]] for md in (m.get("top_media") or [])]
    _table(ws2, r2 + 1, med_hdr, med_rows, [22] + [14] * len(brands) + [14, 14])
    ws2.freeze_panes = "A5"

    # Sheet 3: 负面议题聚类对标
    ws3 = wb.create_sheet("负面议题聚类对标")
    r3 = _banner(ws3, len(brands) + 2, f"{sname} · 负面敏感议题独立篇数横向对标", "基于多页负面切片去重后按敏感议题聚类")
    t_hdr = ["敏感议题分类"] + [b["short_name"] for b in brands] + ["合计"]
    t_rows = [[t["topic"]] + [t["per_brand"].get(b["short_name"], 0) for b in brands] + [t["total"]] for t in (m.get("topic_matrix") or [])]
    _table(ws3, r3, t_hdr, t_rows, [28] + [16] * len(brands) + [14])
    ws3.freeze_panes = "A5"

    # Sheet 4: 司法与监管记录时效分层对标
    ws4 = wb.create_sheet("司法与监管记录时效分层对标")
    r4 = _banner(ws4, 8, f"{sname} · 司法与监管记录时效分层对标（当前近12月 vs 历史已结）", f"统一窗口切分点：{(m.get('kpis') or {}).get('cutoff_date', '-')}")
    rk_rows = [
        [
            b["name"], b["risk"]["backing_tier"],
            f"失信 {b['risk']['dishonest']} / 限高 {b['risk']['limited']}",
            b["risk"]["enf_current"], f"{b['risk']['enf_historical']}（累计 {b['risk']['enf_total']}，最新 {b['risk']['enf_latest_hist'] or '-'}）",
            f"开庭 {b['risk']['kt_current']} / 文书 {b['risk']['jd_current']} / 公告 {b['risk']['ca_current']}",
            f"近12月 {b['risk']['pen_current']} / 累计 {b['risk']['pen_total']}",
            f"当前在列 {b['risk']['anom_current']} / 累计 {b['risk']['anom_total']}",
        ]
        for b in brands
    ]
    r4 = _table(
        ws4, r4,
        ["对标品牌", "时效分层评级", "当前失信/限高", "近12月新增被执行", "历史(>12月)被执行", "近12月常规涉诉", "行政处罚", "经营异常"],
        rk_rows,
        [28, 22, 18, 16, 28, 28, 18, 18],
        wrap_cols={5, 6},
        center_cols={2, 4},
    )
    ws4.cell(r4, 1, "多品牌负面舆情精选核查台账").font = _SEC_FONT
    _table(
        ws4, r4 + 1,
        ["品牌", "发布时间", "时效窗口", "敏感议题", "新闻标题", "来源媒体", "转载数", "内容摘要"],
        [[r["brand"], r["pub_time"], r["time_bucket"], r["topic"], r["title"], r["source"], r["reprint_count"], r["summary"]] for r in (m.get("negative_ledger") or [])[:120]],
        [14, 14, 12, 18, 38, 18, 10, 42],
        wrap_cols={5, 8},
        center_cols={1, 2, 3, 7},
    )
    ws4.freeze_panes = "A5"

    # Sheet 5: 口径边界与术语注释
    _append_caliber_sheet(
        wb, subject_name=sname,
        cf=m.get("caliber_formal") or {},
        hyg=m.get("data_hygiene") or {},
        glossary=_SCENARIO_GLOSSARY["compare"],
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_risk_verify_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    core = payload.get("core_analysis") or {}
    m = core.get("risk_verification") or {}
    ent = str(m.get("enterprise") or "目标企业")
    ts = m.get("tier_summary") or {}
    rk = m.get("risk_snapshot") or {}

    wb = openpyxl.Workbook()

    # Sheet 1: 公开记录核对总览与分级
    ws1 = wb.active
    ws1.title = "公开记录核对总览与分级"
    r1 = _banner(ws1, 3, f"{ent} · 负面报道与公开记录对照", f"{m.get('overall_verdict', '-')} ｜ 统计起始日：{m.get('cutoff_date', '-')}")
    r1 = _table(
        ws1, r1,
        ["核验指标", "当前值", "口径说明"],
        [[x["label"], x["value"], x["hint"]] for x in (m.get("metrics") or [])]
        + [
            ["有当前或近期同类记录篇数", ts.get("substantiated_current", 0), "报道涉及该主体，另查到当前或近期同类记录。同一事项需逐条核对。"],
            ["同期有一般涉诉记录篇数", ts.get("litigation_backed_current", 0), "报道涉及该主体，同期另有开庭公告、裁判文书或法院公告。"],
            ["历史报道参考篇数", ts.get("historical_reference", 0), "12个月前报道或仅存历史已结风险记录"],
            ["未见同类记录或仅提及篇数", ts.get("pr_noise_or_mislabel", 0), f"约占核验样本 {ts.get('noise_pct', 0):.1f}%（关联方/行业综述/原告维权/行情波动）"],
        ],
        [26, 22, 68],
        wrap_cols={3},
    )
    ws1.cell(r1, 1, "主要发现及核查事项").font = _SEC_FONT
    _table(
        ws1, r1 + 1,
        ["核查事项", "结论标题", "依据与建议"],
        [[c.get("tag", "-"), c.get("title", "-"), sanitize_scope_copy(c.get("body", "-"))] for c in (m.get("executive_highlights") or [])],
        [22, 34, 68],
        wrap_cols={2, 3},
    )
    ws1.freeze_panes = "A5"

    # Sheet 2: 风险时效分层与证据矩阵
    ws2 = wb.create_sheet("风险时效分层与证据矩阵")
    r2 = _banner(ws2, 5, f"{ent} · 负面舆情 vs 司法监管六维公开记录核对矩阵", "严格区分当前存续/近12个月新增与历史>12个月记录")
    r2 = _table(
        ws2, r2,
        ["核验维度", "媒体负面信号", "当前存续或近12个月内的公开记录", "历史(>12月)档案参考", "核验定性"],
        [[x["dimension"], x["media_signal"], x["current_fact"], x["historical_fact"], x["verdict"]] for x in (m.get("verification_matrix") or [])],
        [26, 28, 34, 34, 24],
        wrap_cols={2, 3, 4},
        center_cols={5},
    )
    dual = m.get("risk_dual_track") or {}
    dual_rows = (
        [["当前存续/近12月", x.get("category", "-"), x.get("count", 0), x.get("label", "-"), "优先核验"] for x in (dual.get("current_items") or [])]
        + [["历史已结(>12月)", x.get("category", "-"), x.get("count", 0), x.get("label", "-"), "背景参考"] for x in (dual.get("historical_items") or [])]
    )
    ws2.cell(r2, 1, "近期与历史记录清单（当前 vs 历史）").font = _SEC_FONT
    _table(ws2, r2 + 1, ["时效分层", "风险类别", "计数", "事实摘要", "关注优先级"], dual_rows, [20, 24, 12, 60, 14], wrap_cols={4}, center_cols={1, 3, 5})
    ws2.freeze_panes = "A5"

    # Sheet 3: 司法监管记录样本库
    ws3 = wb.create_sheet("司法监管记录样本库")
    r3 = _banner(ws3, 5, f"{ent} · 公开司法与监管代表证据样本（按时效分层）", f"近12月新增被执行 {rk.get('enf_current', 0)} 条 ｜ 行政处罚 {rk.get('pen_total', 0)} 条 ｜ 经营异常 {rk.get('anom_total', 0)} 条")
    ev_all = (
        [[r["bucket"], r["category"], r["date"], r["detail"], r["severity"]] for r in (m.get("current_evidence_rows") or [])]
        + [[r["bucket"], r["category"], r["date"], r["detail"], "历史参考"] for r in (m.get("historical_evidence_rows") or [])]
    )
    _table(
        ws3, r3,
        ["时效标签", "风险类别", "日期", "案号 / 机关与事由摘要", "风险级别"],
        ev_all,
        [18, 18, 14, 62, 14],
        wrap_cols={4},
        center_cols={1, 2, 3, 5},
        empty_msg="公开司法与监管维度暂未检出具体记录样本。",
    )
    ws3.freeze_panes = "A5"

    # Sheet 4: 负面报道逐条核验清单
    ws4 = wb.create_sheet("负面报道逐条核验清单")
    r4 = _banner(ws4, 8, f"{ent} · 负面报道清单", f"去重后共 {len(m.get('verified_negatives') or [])} 篇。{NEWS_RECORD_LIMIT}")
    _table(
        ws4, r4,
        ["核验分级", "发布日期", "时效窗口", "敏感议题", "指向判定", "负面新闻标题", "来源/转载", "司法与监管对照依据"],
        [
            [r["verify_tier"], r["pub_time"], r["time_bucket"], r["topic"], r["directness"], r["title"], f"{r['source']} ({r['reprint_count']}x)", r["verify_basis"]]
            for r in (m.get("verified_negatives") or [])
        ],
        [18, 14, 12, 18, 14, 38, 18, 48],
        wrap_cols={6, 8},
        center_cols={1, 2, 3, 5},
        empty_msg="当前样本未检出负面报道条目。",
    )
    ws4.freeze_panes = "A5"

    # Sheet 5: 口径边界与术语注释
    _append_caliber_sheet(
        wb, subject_name=ent,
        cf=m.get("caliber_formal") or {},
        hyg=m.get("data_hygiene") or {},
        glossary=_SCENARIO_GLOSSARY["risk_verify"],
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 3. Editable Word (.docx) Renderer (`compare` & `risk_verify`)
# --------------------------------------------------------------------------- #

def build_scenario_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str,
) -> pathlib.Path:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    meta = get_scenario_meta(mode)
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    is_dry = bool(ds.get("dry_run"))

    # Batch rasterize Cover BG + all pre-rendered SVGs in ONE Playwright Chromium call
    extracted_charts = _extract_labeled_svgs(cockpit_html)
    raster_jobs: List[Tuple[str, str, int]] = [("_cover_bg", _build_cover_bg_svg(), 840)]
    for key, _, svg, w_px in extracted_charts:
        raster_jobs.append((key, svg, w_px))
    png_by_key = _rasterize_svgs_to_png_bytes(raster_jobs)

    doc = docx.Document()
    sec_cover = doc.sections[0]
    sec_cover.page_width = Cm(21.0)
    sec_cover.page_height = Cm(29.7)
    sec_cover.top_margin = Cm(1.8)
    sec_cover.bottom_margin = Cm(1.8)
    sec_cover.left_margin = Cm(2.4)
    sec_cover.right_margin = Cm(2.4)

    if mode == "compare":
        m = core.get("brand_compare") or {}
        subject_name = str(m.get("subject_name") or "多品牌舆情对标")
        kpis = m.get("kpis") or {}
        alert_lbl = f"横向对标 {kpis.get('brand_count', 0)} 品牌"
        neg_cnt_cover = kpis.get("combined_negative", 0)
        kpi_tiles = [
            ("对标品牌数", f"{kpis.get('brand_count', 0)} 家", subject_name),
            ("全量声量合计", f"{int(kpis.get('combined_volume') or 0):,} 条", f"正面 {int(kpis.get('combined_positive') or 0):,} 条"),
            ("负面合计(原值单列)", f"{int(kpis.get('combined_negative') or 0):,} 条", f"独立负面样本 {kpis.get('sample_neg_unique', 0)} 篇"),
            ("当前或近期记录 / 历史样本", f"{kpis.get('cur_redline_total', 0)} / {kpis.get('hist_redline_total', 0)}", f"切分点 {kpis.get('cutoff_date', '-')}"),
        ]
        toc_titles = [
            "多品牌声量、情感构成与12个月走势对标",
            "负面敏感议题聚类与高频传播媒体",
            "各品牌当前、近期及历史公开记录",
            "多品牌代表负面舆情精选核查",
            "附录一：口径与边界",
            "附录二：指标口径与专业术语注释",
        ]
    else:
        m = core.get("risk_verification") or {}
        subject_name = str(m.get("enterprise") or "目标企业")
        cnt = m.get("counts") or {}
        ts = m.get("tier_summary") or {}
        rk = m.get("risk_snapshot") or {}
        alert_lbl = str(m.get("overall_verdict") or "负面报道与公开记录对照")
        neg_cnt_cover = cnt.get("neg", 0)
        kpi_tiles = [
            ("全量负面(原值单列)", f"{cnt.get('neg', 0)} 条", f"占全量约 {cnt.get('neg_pct', 0):.2f}%"),
            ("当前或近期同类记录 / 同期有涉诉记录", f"{ts.get('substantiated_current', 0)} / {ts.get('litigation_backed_current', 0)} 篇", f"核验样本共 {ts.get('total_verified', 0)} 篇"),
            ("未见同类记录或仅提及 / 历史报道", f"{ts.get('pr_noise_or_mislabel', 0)} / {ts.get('historical_reference', 0)} 篇", f"前一类占比约 {ts.get('noise_pct', 0):.1f}%"),
            ("近12月被执行/处罚/异常", f"{rk.get('enf_current', 0)} / {rk.get('pen_current', 0)} / {rk.get('anom_current', 0)}", f"历史被执行 {rk.get('enf_historical', 0)} 条"),
        ]
        toc_titles = [
            "司法与监管记录（当前存续、近12个月新增及历史）",
            "负面舆情 vs 司法监管六维公开记录核对与图谱",
            "司法与监管记录代表证据档案",
            "负面报道逐条核验清单（公开记录优先置顶）",
            "附录一：口径与边界",
            "附录二：指标口径与专业术语注释",
        ]

    _add_cover_page(
        doc,
        subject_name=subject_name,
        alert_level=alert_lbl,
        neg_count=neg_cnt_cover,
        dry_run=is_dry,
        gen_date=gen_date,
        deep_on=True,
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
    sec_body.different_first_page_header_footer = False
    sec_body.header.is_linked_to_previous = False
    sec_body.footer.is_linked_to_previous = False

    hdr_p = sec_body.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _style_run(hdr_p.add_run(f"{meta['docx_prefix']} · {subject_name}"), size=8.0, color=_MUTED)
    ftr_p = sec_body.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _style_run(ftr_p.add_run(f"{meta['label']} ｜ {subject_name} ｜ 生成日期：{gen_date}"), size=7.8, color=_MUTED)

    _add_executive_summary_page(
        doc,
        subject_name=subject_name,
        kpi_tiles=kpi_tiles,
        exec_cards=m.get("executive_highlights") or [],
        toc_titles=toc_titles,
        alert_level=alert_lbl,
        payload=payload,
    )

    fig_idx = 0

    def _embed_charts_slice(keys_slice: Sequence[Tuple[str, str, str, int]]) -> None:
        nonlocal fig_idx
        for k, title, _, _ in keys_slice:
            if k in png_by_key:
                fig_idx += 1
                _add_figure_block(doc, f"图 {fig_idx}：{title}", png_by_key[k], width_cm=16.0)

    cf = m.get("caliber_formal") or {}

    if mode == "compare":
        brands = list(m.get("brands") or [])
        topics = list(m.get("topic_matrix") or [])
        top_media = list(m.get("top_media") or [])
        ledger = list(m.get("negative_ledger") or [])

        _add_section_heading(doc, "一、多品牌声量、情感构成与12个月走势对标", "负面报道数单独统计，横向对比声量体量与月度负面波动。")
        _add_styled_table(
            doc,
            ["品牌", "全量声量", "正面(约占比)", "负面(约占比)", "正负比", "近12月正/负", "首位负面议题"],
            [
                [b["short_name"], f"{b['total_volume']:,}", f"{b['pos_count']:,} ({b['pos_ratio_pct']:.1f}%)", f"{b['neg_count']:,} ({b['neg_ratio_pct']:.1f}%)", b["pos_neg_ratio"], f"{b['trend_12m_pos']}/{b['trend_12m_neg']}", b["top_neg_topic"]]
                for b in brands
            ],
            [2.4, 2.0, 2.8, 2.8, 1.6, 2.0, 3.8],
            highlight_cols={3, 6},
        )
        _embed_charts_slice(extracted_charts[:2])

        _add_section_heading(doc, "二、负面敏感议题聚类与高频传播媒体", "去重归并同题转载后对比各品牌负面议题分布与核心媒体源。")
        _embed_charts_slice(extracted_charts[2:4])
        _add_styled_table(
            doc,
            ["敏感议题"] + [b["short_name"] for b in brands] + ["合计"],
            [[t["topic"]] + [str(t["per_brand"].get(b["short_name"], 0)) for b in brands] + [str(t["total"])] for t in topics[:8]],
            [5.4] + [round(9.6 / max(1, len(brands)), 2)] * len(brands) + [2.4],
        )
        _add_sub_heading(doc, "高频传播媒体 Top 8")
        _add_styled_table(
            doc,
            ["媒体来源"] + [b["short_name"] for b in brands] + ["合计"],
            [[md["source"]] + [str(md["per_brand"].get(b["short_name"], 0)) for b in brands] + [str(md["total"])] for md in top_media[:8]],
            [5.4] + [round(9.6 / max(1, len(brands)), 2)] * len(brands) + [2.4],
        )

        _add_section_heading(doc, "三、各品牌当前、近期及历史公开记录", "分列当前存续或近12个月新增的记录，以及12个月前的历史记录。")
        _add_styled_table(
            doc,
            ["品牌", "时效分层评级", "当前失信、限高及近期执行", "历史(>12月)执行记录", "近12月常规涉诉", "处罚 / 异常"],
            [
                [
                    b["short_name"], b["risk"]["backing_tier"],
                    f"失信{b['risk']['dishonest']}/限高{b['risk']['limited']}/被执行{b['risk']['enf_current']}",
                    f"历史{b['risk']['enf_historical']}(累计{b['risk']['enf_total']})",
                    f"开庭{b['risk']['kt_current']}/文书{b['risk']['jd_current']}",
                    f"罚{b['risk']['pen_total']}/异{b['risk']['anom_total']}",
                ]
                for b in brands
            ],
            [2.2, 3.0, 3.2, 3.2, 3.4, 2.4],
            highlight_cols={1, 2},
        )
        _embed_charts_slice(extracted_charts[4:])

        _add_section_heading(doc, "四、多品牌代表负面舆情精选核查", "近12个月负面报道优先置顶。")
        _add_styled_table(
            doc,
            ["品牌", "发布时间", "议题", "新闻标题", "来源"],
            [[r["brand"], r["pub_time"], r["topic"], r["title"], f"{r['source']}({r['reprint_count']}x)"] for r in ledger[:18]],
            [2.0, 2.2, 2.8, 7.6, 2.8],
        )

        _add_section_heading(doc, "附录一：口径与边界", "统一披露本次多品牌舆情对标的数据范围、公开参考依据与阅读使用边界。")
        _add_styled_table(
            doc,
            ["口径维度", "说明"],
            [
                ["数据范围", cf.get("data_scope", "-")],
                ["参考依据", cf.get("reference_basis", "-")],
                ["需要注意的点", cf.get("attention_text", "-")],
            ],
            [3.4, 14.0],
            highlight_cols={1},
        )

        _add_section_heading(doc, "附录二：指标口径与专业术语注释", "")
        _add_styled_table(doc, ["专业术语", "口径定义与业务解读"], [[t, d] for t, d in _SCENARIO_GLOSSARY["compare"]], [4.2, 13.2], highlight_cols={1}, cell_pad_v=40)

    else:
        dual = m.get("risk_dual_track") or {}
        cur_items = list(dual.get("current_items") or [])
        hist_items = list(dual.get("historical_items") or [])
        _add_section_heading(doc, "一、司法与监管记录（当前存续、近12个月新增及历史）", f"统计起始日：{m.get('cutoff_date', '-')} ｜ {dual.get('verdict', '-')}")
        _add_callout(
            doc,
            f"按时间查看公开记录：{dual.get('verdict', '-')}",
            [
                "当前存续 / 近12个月新增风险：" + ("；".join(str(x.get("label") or "") for x in cur_items[:5]) or "未检出当前在列或近12个月新增实质风险"),
                "历史已结 / 12个月前风险：" + ("；".join(str(x.get("label") or "") for x in hist_items[:5]) or "未检出12个月前历史风险记录"),
            ],
            bg_hex=_RED_BG if any(x.get("severity") == "high" for x in cur_items) else _LIGHT_BG,
            border_hex="DC2626" if any(x.get("severity") == "high" for x in cur_items) else _NAVY,
        )

        _add_section_heading(doc, "二、负面舆情 vs 司法监管六维公开记录核对与图谱", "逐维度对照媒体负面与当前/历史司法监管记录。")
        _add_styled_table(
            doc,
            ["核验维度", "媒体负面信号", "当前存续/近12月事实", "历史(>12月)参考", "核验定性"],
            [[x["dimension"], x["media_signal"], x["current_fact"], x["historical_fact"], x["verdict"]] for x in (m.get("verification_matrix") or [])],
            [3.2, 3.2, 4.0, 3.8, 3.2],
            highlight_cols={2, 4},
        )
        _embed_charts_slice(extracted_charts)

        _add_section_heading(doc, "三、司法与监管记录代表证据档案", "当前存续/近12个月案号优先置顶，供法务直接复核。")
        cur_ev = list(m.get("current_evidence_rows") or [])
        hist_ev = list(m.get("historical_evidence_rows") or [])
        _add_styled_table(
            doc,
            ["时效标签", "类别", "日期", "案号 / 机关与事由摘要", "级别"],
            [[r["bucket"], r["category"], r["date"], r["detail"], r["severity"]] for r in cur_ev[:16]],
            [2.4, 2.2, 2.2, 8.6, 2.0],
            empty_note="当前存续及近12个月内未检出司法或监管记录样本。",
        )
        if hist_ev:
            _add_sub_heading(doc, "历史已结 / 12个月前参考样本")
            _add_styled_table(
                doc,
                ["时效标签", "类别", "日期", "案号 / 机关与事由摘要"],
                [[r["bucket"], r["category"], r["date"], r["detail"]] for r in hist_ev[:10]],
                [2.6, 2.6, 2.4, 9.8],
            )

        _add_section_heading(doc, "四、负面报道样本", NEWS_RECORD_LIMIT)
        v_negs = list(m.get("verified_negatives") or [])
        # Show top 14 substantiated/lit-backed + up to 6 noise examples so reader sees BOTH sides cleanly
        primary_rows = [r for r in v_negs if r["verify_tier"] in ("有当前或近期同类记录", "同期有一般涉诉记录")][:14]
        secondary_rows = [r for r in v_negs if r["verify_tier"] not in ("有当前或近期同类记录", "同期有一般涉诉记录")][:8]
        show_rows = (primary_rows + secondary_rows) or v_negs[:16]
        _add_styled_table(
            doc,
            ["核验分级", "日期", "议题", "负面标题", "司法与监管对照依据"],
            [[r["verify_tier"], r["pub_time"], r["topic"], r["title"], r["verify_basis"]] for r in show_rows],
            [2.5, 2.1, 2.4, 5.2, 5.2],
            highlight_cols={0, 4},
            empty_note="当前样本未检出负面报道条目。",
        )

        _add_section_heading(doc, "附录一：口径与边界", "统一披露本次负面报道与公开记录对照的数据范围、公开参考依据与阅读使用边界。")
        _add_styled_table(
            doc,
            ["口径维度", "说明"],
            [
                ["数据范围", cf.get("data_scope", "-")],
                ["参考依据", cf.get("reference_basis", "-")],
                ["需要注意的点", cf.get("attention_text", "-")],
            ],
            [3.4, 14.0],
            highlight_cols={1},
        )

        _add_section_heading(doc, "附录二：指标口径与专业术语注释", "")
        _add_styled_table(doc, ["专业术语", "口径定义与业务解读"], [[t, d] for t, d in _SCENARIO_GLOSSARY["risk_verify"]], [4.2, 13.2], highlight_cols={1}, cell_pad_v=40)

    out = pathlib.Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


# --------------------------------------------------------------------------- #
# 4. Executive IM Markdown Brief (`compare` & `risk_verify`)
# --------------------------------------------------------------------------- #

def render_scenario_brief_md(payload: Mapping[str, Any]) -> str:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    if mode == "compare":
        m = core.get("brand_compare") or {}
        sname = str(m.get("subject_name") or "多品牌舆情对标")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        brands = list(m.get("brands") or [])
        topics = list(m.get("topic_matrix") or [])
        lines: List[str] = [
            f"# 多品牌舆情对标速报 · {sname}",
            "",
            "## 一、主要发现",
            "",
        ]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "",
            "## 二、口径与边界",
            "",
            f"- **数据范围**：{highlight_conclusion_markdown(cf.get('data_scope', '-'))}",
            f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis', '-'))}",
            f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text', '-'))}",
            "",
            "## 三、核心量化指标与品牌横向对照",
            "",
            "| 指标 | 数值 | 口径说明 |",
            "| --- | --- | --- |",
        ])
        for met in (m.get("metrics") or []):
            lines.append(f"| **{met['label']}** | `{met['value']}` | {sanitize_scope_copy(met['hint'])} |")
        lines.extend([
            "",
            "| 对标品牌 | 全量声量 | 正面(约占比) | 负面(约占比) | 正负比 | 近12月正/负 | 当前或近期记录 / 历史样本 | 时效分层评级 |",
            "| --- | ---: | --- | --- | --- | --- | --- | --- |",
        ])
        for b in brands:
            rk = b["risk"]
            lines.append(
                f"| **{b['short_name']}** | `{b['total_volume']:,}` | `{b['pos_count']:,}` (约 {b['pos_ratio_pct']:.2f}%) | `{b['neg_count']:,}` (约 {b['neg_ratio_pct']:.2f}%) | `{b['pos_neg_ratio']}` | `{b['trend_12m_pos']}/{b['trend_12m_neg']}` | `{rk['cur_redline_total']} / {rk['hist_redline_total']}` | {rk['backing_tier']} |"
            )
        lines.extend(["", "## 四、负面敏感议题横向聚类", ""])
        for t in topics[:6]:
            per_s = " ｜ ".join(f"{b['short_name']} {t['per_brand'].get(b['short_name'], 0)} 篇" for b in brands)
            lines.append(f"- **{t['topic']}**（合计 {t['total']} 篇）：{per_s}")
        lines.extend([
            "",
            "## 五、数据问题发现以及处理方式",
            "",
            f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
        ])
        for fa in (hyg.get("findings_and_actions") or []):
            lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
        lines.extend(["", "## 六、指标口径与专业术语注释", ""])
        for t, d in _SCENARIO_GLOSSARY["compare"]:
            lines.append(f"- **{t}**：{d}")
        lines.extend(["", "---", f"注：完整交互式对比看板、图表与可编辑 Office 台账请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
        return "\n".join(lines).rstrip() + "\n"

    # risk_verify
    m = core.get("risk_verification") or {}
    ent = str(m.get("enterprise") or "目标企业")
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}
    dual = m.get("risk_dual_track") or {}
    cur_items = list(dual.get("current_items") or [])
    hist_items = list(dual.get("historical_items") or [])
    lines = [
        f"# 负面报道与公开记录对照速报 · {ent}",
        "",
        "## 一、核查摘要",
        "",
    ]
    for c in (m.get("executive_highlights") or [])[:4]:
        lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
    lines.extend([
        "",
        "## 二、口径与边界",
        "",
        f"- **数据范围**：{highlight_conclusion_markdown(cf.get('data_scope', '-'))}",
        f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis', '-'))}",
        f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text', '-'))}",
        "",
        "## 三、风险时效分层（当前存续/近12个月 vs 历史已结）",
        "",
        f"- **核查结果**：{dual.get('verdict', m.get('overall_verdict', '-'))}（窗口切分点：{m.get('cutoff_date', '-')}）",
        "- **当前存续 / 近12个月新增风险**：" + ("；".join(str(x.get("label") or "") for x in cur_items[:6]) or "未检出当前在列或近12个月新增实质风险"),
        "- **历史已结 / 12个月前风险**：" + ("；".join(str(x.get("label") or "") for x in hist_items[:6]) or "未检出12个月前历史风险记录"),
        "",
        "## 四、核心量化指标与六维核验矩阵",
        "",
        "| 指标 | 数值 | 口径说明 |",
        "| --- | --- | --- |",
    ])
    for met in (m.get("metrics") or []):
        lines.append(f"| **{met['label']}** | `{met['value']}` | {sanitize_scope_copy(met['hint'])} |")
    lines.extend([
        "",
        "| 核验维度 | 媒体负面信号 | 当前存续/近12月事实 | 核验定性 |",
        "| --- | --- | --- | --- |",
    ])
    for x in (m.get("verification_matrix") or []):
        lines.append(f"| **{x['dimension']}** | {x['media_signal']} | {x['current_fact']} | `{x['verdict']}` |")
    lines.extend([
        "",
        "## 五、数据问题发现以及处理方式",
        "",
        f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
    ])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
    lines.extend(["", "## 六、指标口径与专业术语注释", ""])
    for t, d in _SCENARIO_GLOSSARY["risk_verify"]:
        lines.append(f"- **{t}**：{d}")
    lines.extend(["", "---", f"注：完整交互式核验看板、图表与可编辑 Office 台账请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
    return "\n".join(lines).rstrip() + "\n"
