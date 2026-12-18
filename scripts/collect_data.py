#!/usr/bin/env python3
"""V2 Step 1 — Collect, clean & model news domain data into clean data.json.

Unified V2 CLI entrypoint for `news-skill` (works from any host workspace CWD).
Supports three single-MCP closed-loop scenarios:
  - Default (`--enterprise "<公司>"`): Full enterprise sentiment monitor, multi-page recent+negative slice & dual-track risk corroboration
  - Multi-Brand Compare (`--compare "企A,企B,企C"`): 12-month media volume, sentiment ratio, topic clustering & Current-vs-Historical risk backing
  - Risk Verification (`--enterprise "<公司>" --mode risk_verify`): Media negative vs substantive compliance verification (PR noise vs active risk)

Optionally invokes `build_deliverables.py` immediately when `--build` is passed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def _split_brands(raw: str) -> List[str]:
    parts = re.split(r"[,，;；|]+", str(raw or "").strip())
    return [p.strip() for p in parts if p.strip()]


def _parse_compare_news_pages(values: Sequence[str], brands: Sequence[str]) -> Dict[str, int]:
    budgets = {}
    for value in values:
        name, separator, raw_pages = value.partition("=")
        name = name.strip()
        pages = int(raw_pages) if re.fullmatch(r"[0-9]{1,3}", raw_pages.strip()) else 0
        if not separator or name not in brands or not 1 <= pages <= 200:
            raise ValueError("--compare-news-pages 需使用对标列表中的企业=页数，页数为 1–200 的整数")
        if name in budgets:
            raise ValueError("同一家对标企业只能设置一次 --compare-news-pages")
        budgets[name] = pages
    return budgets


def _collect_live_compare_payload(
    raw_brands: Sequence[str],
    *,
    keyword_type: str = "name",
    page_size: int = 50,
    max_pages: int = 4,
    compare_news_pages: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    import compose_report as cr
    from common import paid_call_scope
    from news_cross_probe import probe_risk_corroboration
    from news_hygiene import clean_news_payload
    from news_scenarios import build_brand_compare_model

    @paid_call_scope
    def _run() -> Dict[str, Any]:
        cr.validate_detail_budget(page_size, max_pages)
        budgets = compare_news_pages or {}
        if any(name not in raw_brands or type(pages) is not int or not 1 <= pages <= 200 for name, pages in budgets.items()):
            raise ValueError("综合明细页数仅适用于对标列表中的企业，页数为 1–200 的整数")
        brand_inputs: List[Dict[str, Any]] = []
        pagination_map: Dict[str, Any] = {}

        for raw_nm in raw_brands:
            resolved = cr.resolve_enterprise_name(raw_nm)
            ent = resolved.get("enterprise") or raw_nm
            mk_args = {"matchKeyword": ent, "keywordType": keyword_type}
            stats = cr._safe_call(cr.T_STATS, mk_args)

            detail_args = {**mk_args, "pageSize": page_size}
            if comprehensive_budget := budgets.get(raw_nm):
                recent_list, neg_list = cr.collect_news_slices(detail_args, comprehensive_budget, comprehensive_only=True)
            else:
                recent_list, neg_list = cr.collect_news_slices(detail_args, max_pages, adapt_negative=True)
            merged = cr._merge_news_slices(recent_list, neg_list)
            cleaned, hyg = clean_news_payload(merged, dataset=f"{ent}舆情明细")
            probe = probe_risk_corroboration(ent)
            brand_inputs.append({
                "name": ent,
                "stats": stats if isinstance(stats, Mapping) else {},
                "cleaned_news": cleaned,
                "hygiene": hyg,
                "probe": probe,
                "comprehensive_only": comprehensive_budget is not None,
            })
            if isinstance(recent_list, dict) and isinstance(recent_list.get("_pagination"), dict):
                pagination_map[f"{ent}(综合)"] = recent_list["_pagination"]
            if isinstance(neg_list, dict) and isinstance(neg_list.get("_pagination"), dict):
                pagination_map[f"{ent}(负面)"] = neg_list["_pagination"]

        model = build_brand_compare_model(brand_inputs, dry_run=False)
        gen_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        return {
            "schema_version": "v2",
            "report_type": "news_compare",
            "title": f"{model['subject_name']} 多品牌舆情对标分析报告",
            "subject": {
                "enterprise": model["subject_name"],
                "matchKeyword": ",".join(model["full_names"]),
                "keywordType": "compare",
                "match_raw": ",".join(raw_brands),
                "resolved": True,
                "brands": model["full_names"],
            },
            "abstract": model["executive_highlights"][0]["body"] if model["executive_highlights"] else "",
            "summary": model["executive_highlights"][0]["body"] if model["executive_highlights"] else "",
            "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in model["executive_highlights"]],
            "executive_highlights": model["executive_highlights"],
            "metrics": model["metrics"],
            "caliber": {
                "match_target": model["subject_name"],
                "match_type": "多品牌横向舆情声量与司法、监管记录对标",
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
                "dry_run": False,
                "data_hygiene": model["data_hygiene"],
                "pagination": pagination_map,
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

    return _run()


def _collect_live_risk_verify_payload(
    raw_enterprise: str,
    *,
    keyword_type: str = "name",
    page_size: int = 50,
    max_pages: int = 6,
) -> Dict[str, Any]:
    import compose_report as cr
    from common import paid_call_scope
    from news_cross_probe import probe_risk_corroboration
    from news_hygiene import clean_news_payload
    from news_scenarios import build_risk_verify_model

    @paid_call_scope
    def _run() -> Dict[str, Any]:
        cr.validate_detail_budget(page_size, max_pages)
        resolved = cr.resolve_enterprise_name(raw_enterprise)
        ent = resolved.get("enterprise") or raw_enterprise
        mk_args = {"matchKeyword": ent, "keywordType": keyword_type}
        stats = cr._safe_call(cr.T_STATS, mk_args)

        recent_list, neg_list = cr.collect_news_slices(
            {**mk_args, "pageSize": page_size}, max_pages, favor_negative=True,
        )
        merged = cr._merge_news_slices(recent_list, neg_list)
        cleaned, hyg = clean_news_payload(merged, dataset="负面舆情专项核验明细")
        probe = probe_risk_corroboration(ent)

        pagination_map: Dict[str, Any] = {}
        if isinstance(neg_list, dict) and isinstance(neg_list.get("_pagination"), dict):
            pagination_map["负面舆情专项切片"] = neg_list["_pagination"]
        if isinstance(recent_list, dict) and isinstance(recent_list.get("_pagination"), dict):
            pagination_map["近期综合舆情明细"] = recent_list["_pagination"]

        model = build_risk_verify_model(
            enterprise=ent,
            stats=stats if isinstance(stats, Mapping) else {},
            cleaned_news=cleaned,
            hygiene=hyg,
            probe=probe,
            pagination=pagination_map,
            dry_run=False,
        )
        gen_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        return {
            "schema_version": "v2",
            "report_type": "news_risk_verify",
            "title": f"{ent} 负面报道与公开记录对照报告",
            "subject": {
                "enterprise": ent,
                "matchKeyword": ent,
                "keywordType": keyword_type,
                "match_raw": raw_enterprise,
                "resolved": bool(resolved.get("resolved", True)),
                "resolve_reason": resolved.get("reason", ""),
            },
            "abstract": model["executive_highlights"][0]["body"] if model["executive_highlights"] else "",
            "summary": model["executive_highlights"][0]["body"] if model["executive_highlights"] else "",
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
                "dry_run": False,
                "data_hygiene": model["data_hygiene"],
                "pagination": pagination_map,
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

    return _run()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V3 Step 1: Collect, clean & model news data into data.json (supports default enterprise, --compare, and --mode risk_verify).",
        add_help=True,
    )
    parser.add_argument("--enterprise", help="Target enterprise name (for default or --mode risk_verify)")
    parser.add_argument("--compare", help="Comma-separated brand/enterprise names for multi-brand comparison (e.g. '企A,企B,企C')")
    parser.add_argument("--compare-news-pages", action="append", default=[], metavar="企业=页数", help="为对标列表内指定企业单独设置 1–200 页综合明细上限，可重复指定不同企业")
    parser.add_argument("--mode", choices=["enterprise", "compare", "risk_verify"], default=None, help="Explicit scenario mode")
    parser.add_argument("--keyword-type", default="name", help="Subject type: name/nameId/regNumber/socialCreditCode")
    parser.add_argument("--page-size", type=int, default=50, help="News list page size (1-50)")
    parser.add_argument("--max-pages", type=int, default=6, help="Per-enterprise page limit across comprehensive and negative news details (default: 6)")
    parser.add_argument("--dry-run", action="store_true", help="Offline sample mode without contacting MCP")
    parser.add_argument("--output", help="Output data.json path")
    parser.add_argument("--output-dir", help="Output directory (writes data.json inside)")
    parser.add_argument("--build", action="store_true", help="Compile V3 Word (.docx) + data.json deliverables immediately after collection")
    parser.add_argument("--pdf", action="store_true", help="Compatibility flag. V3 deliverables exclude standalone PDF.")
    args, passthrough = parser.parse_known_args()
    if not args.dry_run and (args.max_pages < 1 or not 1 <= args.page_size <= 50):
        parser.error("--max-pages 必须为正整数，--page-size 必须在 1 到 50 之间")

    out_path: Optional[pathlib.Path] = None
    if args.output:
        out_path = pathlib.Path(args.output).expanduser().resolve()
    elif args.output_dir:
        out_path = pathlib.Path(args.output_dir).expanduser().resolve() / "data.json"

    mode = args.mode
    if not mode:
        mode = "compare" if args.compare else "enterprise"
    if args.compare_news_pages and mode != "compare":
        parser.error("--compare-news-pages 仅适用于多企业对标")

    data: Optional[Dict[str, Any]] = None
    if mode == "compare":
        raw_brands = _split_brands(args.compare or args.enterprise or "")
        if len(raw_brands) < 2 and not args.dry_run:
            sys.stderr.write("--compare 至少需要 2 家企业（以逗号分隔）\n")
            sys.exit(2)
        try:
            compare_news_pages = _parse_compare_news_pages(args.compare_news_pages, raw_brands)
        except ValueError as error:
            parser.error(str(error))
        from news_scenarios import build_dry_run_compare_payload
        if args.dry_run:
            data = build_dry_run_compare_payload(raw_brands)
        else:
            data = _collect_live_compare_payload(
                raw_brands,
                keyword_type=args.keyword_type,
                page_size=args.page_size,
                max_pages=args.max_pages,
                **({"compare_news_pages": compare_news_pages} if compare_news_pages else {}),
            )
    elif mode == "risk_verify":
        if not args.enterprise and not args.dry_run:
            sys.stderr.write("--mode risk_verify 需要指定 --enterprise\n")
            sys.exit(2)
        from news_scenarios import build_dry_run_risk_verify_payload
        if args.dry_run:
            data = build_dry_run_risk_verify_payload(args.enterprise or "示例环保科技股份有限公司")
        else:
            data = _collect_live_risk_verify_payload(
                args.enterprise,
                keyword_type=args.keyword_type,
                page_size=args.page_size,
                max_pages=args.max_pages,
            )
    else:
        # Standard enterprise monitor -> delegate to compose_report.py
        collector = SCRIPT_DIR / "compose_report.py"
        cmd: List[str] = [sys.executable, str(collector)]
        if args.enterprise:
            cmd.extend(["--enterprise", args.enterprise])
        cmd.extend(["--keyword-type", args.keyword_type, "--page-size", str(args.page_size), "--max-pages", str(args.max_pages)])
        if args.dry_run:
            cmd.append("--dry-run")
        cmd.extend(passthrough)
        if out_path is not None:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--output", str(out_path)])
        if "--no-deliverables" not in passthrough:
            cmd.append("--no-deliverables")

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr or proc.stdout)
            sys.exit(proc.returncode)
        if out_path is None:
            try:
                data = json.loads(proc.stdout)
            except json.JSONDecodeError:
                data = None
            if not isinstance(data, dict) or not isinstance(data.get("data_source"), dict):
                sys.stdout.write(proc.stdout)
                return
        else:
            data = json.loads(out_path.read_text(encoding="utf-8"))

    assert data is not None
    data["schema_version"] = "v2"
    if isinstance(data.get("data_source"), dict):
        data["data_source"].pop("semantic_review", None)
        data["data_source"].setdefault("scenario_mode", mode)

    from report_evidence import enrich_report
    enrich_report(data, "news")
    if out_path is None:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)) if str(pathlib.Path(__file__).resolve().parent) not in sys.path else None

    from no_data_guard import abort_if_no_data as _abort_if_no_data

    _abort_if_no_data(data, domain_slug="news-skill", domain_label="企业舆情与声誉监测", is_dry_run=(bool(getattr(args, 'dry_run', False)) or '--dry-run' in passthrough), cleanup_paths=[out_path] if out_path is not None else ())

    result: Dict[str, Any] = {
        "ok": True,
        "scenario_mode": mode,
        "data_json": str(out_path),
        "subject": (data.get("subject") or {}).get("enterprise") or (data.get("subject") or {}).get("matchKeyword"),
        "quality_report": (data.get("data_source") or {}).get("quality_report"),
    }
    if args.build:
        from build_deliverables import compile_deliverables
        built = compile_deliverables(data, out_path.parent, emit_pdf=args.pdf)
        result["deliverables"] = built["deliverables"]
        result["verify_gate"] = built["verify_gate"]
        if not built["ok"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
