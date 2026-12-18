#!/usr/bin/env python3
"""Offline interactive Sentiment Monitor, L3 Forensics & Opt-In L4 Risk Corroboration Board HTML for news-skill."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from news_crisis_model import build_news_crisis_model
from news_forensics import build_news_forensics
from static_charts import embed_static_charts
from v2_visual_kit import sanitize_scope_copy


def _esc(val: Any) -> str:
    return html.escape("" if val is None else sanitize_scope_copy(val), quote=True)


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_news_monitor_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline News Sentiment Monitor, L3 Forensics & Opt-In L4 Corroboration HTML."""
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

    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    charts: List[str] = []
    if model.get("sentiment_dist"):
        charts.append(
            _chart_block(
                "4 类情感构成分布（负面报道数单独统计）",
                "pie",
                {"type": "pie", "donut": True, "data": [{"name": s["category"], "value": s["count"]} for s in model["sentiment_dist"]]},
            )
        )
    if model.get("trend_rows"):
        tr = model["trend_rows"]
        charts.append(
            _chart_block(
                "舆情月度走势（负面 vs 正面）",
                "line",
                {
                    "type": "line",
                    "area": False,
                    "x": [t["period"] for t in tr],
                    "series": [
                        {"name": "负面(警戒)", "data": [t["neg"] for t in tr]},
                        {"name": "正面", "data": [t["pos"] for t in tr]},
                    ],
                },
            )
        )
    if model.get("news_sources"):
        top_s = model["news_sources"][:8][::-1]
        charts.append(
            _chart_block(
                "主要媒体来源分布",
                "bar",
                {"type": "bar", "orient": "h", "names": [s["source"][:16] for s in top_s], "values": [s["count"] for s in top_s]},
            )
        )
    tax_list = list(forensics.get("topic_taxonomy") or [])
    if tax_list:
        top_t = tax_list[:8][::-1]
        has_neg = any(int(t.get("negative_count") or 0) > 0 for t in top_t)
        charts.append(
            _chart_block(
                "敏感议题负面报道分布" if has_neg else "热点议题报道分布",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(t.get("topic") or "-")[:16] for t in top_t],
                    "values": [int(t.get("negative_count") or 0) if has_neg else int(t.get("total_count") or 0) for t in top_t],
                },
            )
        )
    if len(charts) < 2:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        charts.append(
            _chart_block(
                "舆情维度证据覆盖度（负面舆情未平滑）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(charts)}</div>'

    fk = forensics.get("summary_kpis") or {}
    kpis = list(model.get("kpis") or [])
    kpis.append({"label": "负面转载放大", "value": str(fk.get("reprint_amplification", "-")), "hint": f"危机拐点 {fk.get('spike_months', 0)} 个月 ｜ 议题：{fk.get('top_sensitive_topic', '-')}"})
    if deep_on:
        corr = forensics.get("risk_corroboration") or {}
        kpis.append({"label": "舆论 vs 司法核验", "value": str(corr.get("verdict", "-")), "hint": "司法与行政处罚公开记录对照"})
    kpi_html = "".join(
        f'<div class="kpi"><div class="kl">{_esc(k["label"])}</div>'
        f'<div class="kv">{_esc(k["value"])}</div>'
        f'<div class="kh">{_esc(k["hint"])}</div></div>'
        for k in kpis
    )
    disc_html = '<div class="notice">' + "".join(f'<div>• {_esc(d)}</div>' for d in model.get("disclosures") or []) + "</div>"
    hygiene_bar = f'<div class="hygiene-bar"><strong>首步数据核查（同题转载归并）：</strong>{_esc(hygiene_text)}</div>' if hygiene_text else ""

    # L3 Forensics Card: Topic Taxonomy + Negative Clusters + Crisis Spikes
    tax_trs = "".join(
        f'<tr><td><strong>{_esc(t["topic"])}</strong></td><td>{t["total_count"]}</td>'
        f'<td><span class="{"badge-red" if t["negative_count"] else "badge"}">{t["negative_count"]}</span></td>'
        f'<td>{_esc(t["neg_ratio_display"])}</td></tr>'
        for t in (forensics.get("topic_taxonomy") or [])
    )
    spike_list = (forensics.get("volatility") or {}).get("spike_months") or []
    spike_badges = "".join(
        f'<span class="badge-red" style="margin:0 6px 6px 0;">{_esc(s["period"])}：负面 {s["neg"]} 条（{_esc(s["signal"])}）</span>'
        for s in spike_list
    ) or '<span class="badge">月度负面波动平稳，暂未检出尖峰拐点</span>'
    l3_html = (
        '<div class="card">'
        '<div class="panel-title">敏感议题拆解、负面转载放大与月度危机拐点</div>'
        f'<div style="margin-bottom:10px;">{spike_badges}</div>'
        '<table><thead><tr><th>敏感议题分类</th><th>报道数</th><th>负面条数</th><th>负面占比参考</th></tr></thead>'
        f'<tbody>{tax_trs or "<tr><td colspan=4 style=color:#64748b;>暂无样本议题分布。</td></tr>"}</tbody></table>'
        '</div>'
    )

    # Judicial & Regulatory Corroboration Card — STRICTLY omitted when deep_on=False
    l4_html = ""
    if deep_on:
        corr = forensics.get("risk_corroboration") or {}
        m_trs = "".join(
            f'<tr><td><strong>{_esc(m["dimension"])}</strong></td>'
            f'<td>{_esc(m["risk_fact"])}</td><td>{_esc(m["news_cross_check"])}</td></tr>'
            for m in (corr.get("matrix") or [])
        )
        probe_obj = corr.get("probe") or {}
        dsamp = probe_obj.get("dual_samples") or {}
        ev_rows: List[str] = []
        for s in (dsamp.get("enforcement_current") or [])[:5]:
            ev_rows.append(f'<tr><td><span class="badge-red">当前/近12月</span></td><td>被执行人</td><td><code>{_esc(s.get("date"))}</code></td><td>案号：{_esc(s.get("case_no"))}</td></tr>')
        for s in (dsamp.get("penalties_current") or [])[:4]:
            ev_rows.append(f'<tr><td><span class="badge-red">当前/近12月</span></td><td>行政处罚</td><td><code>{_esc(s.get("date"))}</code></td><td>{_esc(s.get("authority"))}：{_esc(s.get("content"))}</td></tr>')
        for s in (dsamp.get("anomalies_current") or [])[:4]:
            ev_rows.append(f'<tr><td><span class="badge-red">当前在列/近12月</span></td><td>经营异常</td><td><code>{_esc(s.get("date"))}</code></td><td>{_esc(s.get("authority"))}：{_esc(s.get("reason"))}</td></tr>')
        for s in (dsamp.get("judgment_current") or [])[:4]:
            ev_rows.append(f'<tr><td><span class="badge">近12月涉诉</span></td><td>裁判文书</td><td><code>{_esc(s.get("date"))}</code></td><td>案号：{_esc(s.get("case_no"))}</td></tr>')
        for s in (dsamp.get("penalties_historical") or [])[:3]:
            ev_rows.append(f'<tr><td><span class="badge">历史&gt;12月</span></td><td>历史行政处罚</td><td><code>{_esc(s.get("date"))}</code></td><td>{_esc(s.get("authority"))}：{_esc(s.get("content"))}</td></tr>')
        for s in (dsamp.get("anomalies_historical") or [])[:3]:
            ev_rows.append(f'<tr><td><span class="badge">历史已移出</span></td><td>历史经营异常</td><td><code>{_esc(s.get("date"))}</code></td><td>{_esc(s.get("authority"))}：{_esc(s.get("reason"))}（移出：{_esc(s.get("remove_date"))}）</td></tr>')
        for s in (dsamp.get("enforcement_historical") or [])[:3]:
            if not dsamp.get("enforcement_current"):
                ev_rows.append(f'<tr><td><span class="badge">历史&gt;12月</span></td><td>历史被执行人</td><td><code>{_esc(s.get("date"))}</code></td><td>案号：{_esc(s.get("case_no"))}</td></tr>')
        ev_block = (
            '<div style="margin-top:12px;"><div style="font-size:12.5px;font-weight:700;color:var(--navy);margin-bottom:6px;">当前或近12个月内的公开记录样本</div>'
            '<table><thead><tr><th>时效分层</th><th>风险类型</th><th>记录日期</th><th>案号 / 机关与事由摘要</th></tr></thead>'
            f'<tbody>{"".join(ev_rows)}</tbody></table></div>'
        ) if ev_rows else ""
        l4_html = (
            '<div class="card">'
            f'<div class="panel-title">司法与监管记录核查：{_esc(corr.get("verdict", "司法/监管公开记录对照"))}</div>'
            f'<p style="margin:0 0 10px 0;font-size:12.5px;color:var(--muted);">{_esc(corr.get("summary", ""))}</p>'
            '<table><thead><tr><th>公开记录类型</th><th>司法与监管检出事实</th><th>与舆情侧交叉比对</th></tr></thead>'
            f'<tbody>{m_trs or "<tr><td colspan=3 style=color:#64748b;>已核验目标主体，暂未检出公开记录记录。</td></tr>"}</tbody></table>'
            f'{ev_block}'
            '</div>'
        )

    rows_ordered = (model.get("negative_rows") or []) + [r for r in (model.get("news_rows") or []) if r not in (model.get("negative_rows") or [])]
    fold_limit = 30
    news_tr_parts: List[str] = []
    for idx, r in enumerate(rows_ordered):
        is_neg_row = any(k in r["sentiment"] for k in ("负", "消极"))
        extra_cls = " row-extra" if idx >= fold_limit else ""
        row_cls = ("neg-row" if is_neg_row else "") + extra_cls
        news_tr_parts.append(
            f'<tr data-sent="{_esc(r["sentiment"])}" class="{row_cls.strip()}">'
            f'<td><strong>{_esc(r["title"])}</strong></td>'
            f'<td>{_esc(r["source"])}</td><td><code>{_esc(r["pub_time"])}</code></td>'
            f'<td><span class="{"badge-red" if is_neg_row else "badge"}">{_esc(r["sentiment"])}</span></td>'
            f'<td>{_esc(r["summary"])}</td></tr>'
        )
    news_rows = "".join(news_tr_parts) or '<tr><td colspan="5" style="color:#64748b;">当前未返回新闻舆情样本。</td></tr>'
    fold_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(rows_ordered)}" data-limit="{fold_limit}" onclick="toggleNewsFold(this)">展开全部 {len(rows_ordered)} 条</button>'
        if len(rows_ordered) > fold_limit else ""
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 舆情声誉实时预警看板</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;--red-bg:#fee2e2;--red-fg:#991b1b;--ok-bg:#ecfdf5;--ok-fg:#065f46;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;--red-bg:#450a0a;--red-fg:#fecaca;--ok-bg:#0d2f24;--ok-fg:#6ee7b7;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}}.topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;}}.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.hygiene-bar{{background:var(--ok-bg);color:var(--ok-fg);border-left:4px solid #10b981;padding:9px 14px;border-radius:8px;font-size:12.5px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.kl{{font-size:12px;color:var(--muted);}}.kv{{font-size:19px;font-weight:700;color:var(--navy);margin:4px 0;}}body.theme-dark .kv{{color:var(--accent);}}.kh{{font-size:11.5px;color:var(--muted);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px;}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:15px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-canvas{{width:100%;height:280px;}}
.filter-bar{{display:flex;gap:10px;margin-bottom:10px;}}.filter-bar input,.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:13px;}}
table{{width:100%;border-collapse:collapse;font-size:13px;}}th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tr.neg-row{{background:var(--red-bg);}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11.5px;}}
.badge-red{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dc2626;color:#fff;font-size:11.5px;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
@media print{{.actions,.filter-bar,.btn-mini{{display:none !important;}}.row-extra{{display:none !important;}}}}
</style>
</head>
<body>
<div class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 舆情声誉与负面预警监控看板</h1>
    <div class="sub">预警状态：{_esc(model.get('alert_level'))} | 生成时间：{_esc(model.get('generated_at'))} | 负面报道单独统计</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn" onclick="window.print()">打印/导出 PDF</button>
  </div>
</div>
<div class="wrap">
  {disc_html}
  {hygiene_bar}
  <div class="kpi-grid">{kpi_html}</div>
  {charts_html}
  {l3_html}
  {l4_html}
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
      <div class="panel-title" style="margin:0;border:0;padding:0;">负面置顶与新闻舆情明细流（共 {len(rows_ordered)} 篇独立标题）</div>
      <div style="display:flex;gap:6px;">{fold_btn}<button class="btn-mini" onclick="exportNewsCsv()">导出 CSV</button></div>
    </div>
    <div class="filter-bar">
      <input id="nQ" type="search" placeholder="筛选标题或媒体关键字..." oninput="filterNews()">
      <select id="nSent" onchange="filterNews()"><option value="">全部情感</option><option value="负面">负面</option><option value="正面">正面</option><option value="中性">中性</option></select>
      <span id="newsCnt" style="font-size:11.5px;color:var(--muted);margin-left:auto;">当前显示 {min(len(rows_ordered), fold_limit)} 条</span>
    </div>
    <table id="newsTable"><thead><tr><th>新闻标题</th><th>媒体来源</th><th>发布时间</th><th>情感标签</th><th>内容摘要</th></tr></thead><tbody id="newsBody">{news_rows}</tbody></table>
  </div>
</div>
<script>{vendor_js}</script>
<script>
function filterNews(){{
  var q=(document.getElementById('nQ').value||'').trim().toLowerCase();
  var s=document.getElementById('nSent').value||'';
  var filtering=!!(q||s);
  var shown=0;
  document.querySelectorAll('#newsBody tr[data-sent]').forEach(function(tr){{
    var ok=(!q||tr.textContent.toLowerCase().indexOf(q)>=0)&&(!s||tr.getAttribute('data-sent').indexOf(s)>=0);
    var okFold=filtering||tr.getAttribute('data-expanded')==='1'||!tr.classList.contains('row-extra');
    var vis=ok&&okFold;
    tr.style.display=vis?'table-row':'none';
    if(vis)shown++;
  }});
  var p=document.getElementById('newsCnt');if(p)p.textContent='当前显示 '+shown+' 条';
}}
function toggleNewsFold(btn){{
  var open=btn.getAttribute('data-open')!=='1';
  btn.setAttribute('data-open',open?'1':'0');
  document.querySelectorAll('#newsBody tr.row-extra').forEach(function(tr){{
    tr.setAttribute('data-expanded',open?'1':'0');
    tr.style.display=open?'table-row':'none';
  }});
  btn.textContent=open?('收起至前 '+btn.getAttribute('data-limit')+' 条'):('展开全部 '+btn.getAttribute('data-total')+' 条');
  filterNews();
}}
function exportNewsCsv(){{
  var tbl=document.getElementById('newsTable');if(!tbl)return;
  var rows=[];
  tbl.querySelectorAll('tr').forEach(function(tr){{
    var cols=[];
    tr.querySelectorAll('th,td').forEach(function(c){{cols.push('"'+(c.textContent||'').replace(/\\s+/g,' ').trim().replace(/"/g,'""')+'"');}});
    if(cols.length)rows.push(cols.join(','));
  }});
  var blob=new Blob(['\uFEFF'+rows.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
  var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='舆情监测明细.csv';
  document.body.appendChild(a);a.click();setTimeout(function(){{URL.revokeObjectURL(a.href);a.remove();}},300);
}}
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function')return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var c=frame.querySelector('.chart-canvas');if(!c)return;
    try{{
      var opt=handaasChartOption(JSON.parse(c.getAttribute('data-spec')||'null'));
      if(!opt)return;
      var ch=echarts.init(c);ch.setOption(opt);
      frame.setAttribute('data-chart-state','ready');
    }}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    if 'class="chart-canvas"' in html_doc:
        return embed_static_charts(html_doc, vendor_path)
    return html_doc


def write_news_monitor_html(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_news_monitor_html(payload), encoding="utf-8")
    return out
