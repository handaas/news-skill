#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into final V3 deliverables.

Final V3 deliverables for ALL scenarios (`enterprise`, `compare`, `risk_verify`) of `news-skill`:
  1. Editable Institutional Word Report (`.docx`) with dark-navy cover, colored one-sentence
     `数据洞察`, 2x Retina embedded charts (rasterized from in-memory SVG), clean tables, and
     bottom appendices (`口径与边界` + `指标口径与专业术语注释` only).
  2. Clean structured `data.json`.

Retired formats (`.html`, `.xlsx`, `.md`, `.pdf`, `.pptx`) are never emitted and any stale
retired files in `output_dir` are purged on compile. CLI `--pdf` is accepted as a harmless no-op
for caller compatibility. Automatically executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional

from common import json_dumps, print_json
from deliver_news_scenarios import (
    build_scenario_docx,
    render_compare_html,
    render_risk_verify_html,
)
from news_scenarios import get_scenario_meta, resolve_scenario_mode
from v2_visual_kit import NEWS_RECORD_LIMIT, sanitize_news_copy, sanitize_scope_copy
from verify_gate import verify_directory

_RETIRED_SUFFIXES = (".html", ".htm", ".xlsx", ".md", ".pdf", ".pptx")


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "企业分析")[:40]


def _purge_retired_files(out_dir: pathlib.Path) -> None:
    for item in out_dir.iterdir():
        if item.is_file() and item.suffix.lower() in _RETIRED_SUFFIXES:
            item.unlink()


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "keywordType", "schema_version",
        "report_type", "domain", "kind", "path", "url", "scenario_mode",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        return sanitize_news_copy(sanitize_scope_copy(obj))
    if isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, dict):
        source_fields = {"newsTitle", "newsBrief", "newsSource", "case_no"}
        if any(field in obj for field in ("pub_time", "newsPublishTime", "reprint_count", "newsTitle")):
            source_fields |= {"title", "summary", "source", "url"}
        if any(field in obj for field in ("case_no", "authority", "remove_date")):
            source_fields |= {"content", "reason", "detail", "authority"}
        return {k: v if k in source_fields else _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v2"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    if resolve_scenario_mode(out) in {"compare", "risk_verify"}:
        caliber = out.setdefault("caliber", {})
        previous = str(caliber.get("limit") or "")
        if NEWS_RECORD_LIMIT not in previous:
            caliber["limit"] = f"{previous} {NEWS_RECORD_LIMIT}".strip()
        core = out.get("core_analysis") or {}
        model = core.get("risk_verification") or core.get("brand_compare") or {}
        formal = model.get("caliber_formal") or {}
        attention_points = formal.get("attention_points")
        if isinstance(attention_points, list) and NEWS_RECORD_LIMIT not in attention_points:
            attention_points.append(NEWS_RECORD_LIMIT)
            formal["attention_text"] = " ".join(f"{i}. {item}" for i, item in enumerate(attention_points, 1))
    return out


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    _ = emit_pdf  # V3 compatibility no-op: never emit standalone PDF
    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="news-skill", domain_label="企业舆情与声誉监测")
    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    _purge_retired_files(out_dir)

    if isinstance(ai_insights, Mapping) and ai_insights:
        payload = _merge_ai_insights(dict(payload), ai_insights)
    bundle = _clean_v2_bundle(payload)

    from report_evidence import enrich_report
    enrich_report(bundle, "news")

    scen_mode = resolve_scenario_mode(bundle)
    meta = get_scenario_meta(scen_mode)
    bundle.setdefault("data_source", {})["scenario_mode"] = scen_mode
    bundle.setdefault("core_analysis", {})["scenario_mode"] = scen_mode

    from data_insights_engine import build_data_insights as _build_di
    bundle["data_insights"] = _build_di(bundle)

    subj = bundle.get("subject") or {}
    safe_name = _safe_filename(str(subj.get("enterprise") or subj.get("keywords") or subj.get("matchKeyword") or subj.get("match_raw") or "企业分析"))

    deliverables: List[Dict[str, str]] = []
    if scen_mode in ("compare", "risk_verify"):
        docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"
        # Render scenario HTML strictly in memory to supply pre-rendered ECharts SVGs for 2x Retina Word charts
        cockpit_html = render_compare_html(bundle) if scen_mode == "compare" else render_risk_verify_html(bundle)
        build_scenario_docx(bundle, docx_path, cockpit_html=cockpit_html)
        deliverables = [
            {"kind": "docx", "title": f"{meta['docx_prefix']}（Word DOCX）", "path": str(docx_path)},
        ]
    else:
        import compose_report as _domain_entry
        raw_delivs = list(_domain_entry.generate_deliverables(bundle, out_dir) or [])
        deliverables = [
            d for d in raw_delivs
            if str(d.get("kind") or "") == "docx" or str(d.get("path") or "").lower().endswith(".docx")
        ]

    _purge_retired_files(out_dir)

    data_path = out_dir / "data.json"
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})
    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    from report_layout_flow import apply_institutional_docx_flow as _apply_docx_flow
    for _dx_p in out_dir.glob("*.docx"):
        if _dx_p.is_file() and not _dx_p.name.startswith("~$"):
            _apply_docx_flow(_dx_p, bundle)

    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "scenario_mode": scen_mode,
        "output_dir": str(out_dir),
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into Word (.docx) + data.json deliverables.")
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
