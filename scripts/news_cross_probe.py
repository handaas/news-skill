#!/usr/bin/env python3
"""Cross-MCP judicial & regulatory corroboration probe for news-skill.

Probes target enterprise via news-mcp-server:
  - `enterprise_risk_insight_score`
  - `news_bigdata_litigation_risk_profile`
  - `news_bigdata_penalties`
  - `news_bigdata_business_anomalies`
to corroborate negative media headlines against verified judicial/regulatory actions
(舆论噪音 vs 司法/监管记录).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import threading
import time
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mcp_server_wrapper import local_stdio_env


# 单 MCP 闭环配置：生产环境严格仅连接当前 Skill 专属 MCP 服务（news-mcp-server）；
# 仅在研发测试阶段显式设置 HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP=1 时才允许跨源实验探查。
OWN_ENV_PREFIX = 'NEWS'
OWN_SERVER_DIR = 'news-mcp-server'
SINGLE_MCP_ONLY = True
OWN_ALLOWED_TOOLS = frozenset(['news_bigdata_business_anomalies', 'news_bigdata_fuzzy_search', 'news_bigdata_litigation_risk_profile', 'news_bigdata_news_list', 'news_bigdata_news_stats', 'news_bigdata_penalties'])
PRUNED_TOOLS = frozenset(['enterprise_risk_insight_score'])


def _allow_experimental_cross_mcp() -> bool:
    return os.environ.get("HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP", "").strip().lower() in ("1", "true", "yes")


def _is_placeholder(value: str) -> bool:
    t = (value or "").strip().lower()
    return not t or "your_" in t or "example" in t or t in {"todo", "xxx"}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT", "").strip()
    if env_root:
        p = pathlib.Path(env_root).expanduser()
        if p.exists():
            return p
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "handaas-mcp-server"
        if cand.is_dir():
            return cand
    return None


def _get_own_connection() -> Optional[Dict[str, str]]:
    url = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_URL", "").strip() or os.environ.get("HANDAAS_MCP_URL", "").strip()
    if url and not _is_placeholder(url):
        tok = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_TOKEN", "").strip()
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / OWN_SERVER_DIR / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _get_experimental_connection(domain: str) -> Optional[Dict[str, str]]:
    if not _allow_experimental_cross_mcp():
        return None
    raw_map = os.environ.get("HANDAAS_EXPERIMENTAL_CROSS_SERVERS", "").strip()
    if not raw_map:
        return None
    try:
        mapping = json.loads(raw_map)
    except Exception:
        return None
    cfg = mapping.get(domain) if isinstance(mapping, dict) else None
    if isinstance(cfg, dict):
        url = str(cfg.get("url") or "").strip()
        if url and not _is_placeholder(url):
            return {"mode": "remote", "url": url, "token": str(cfg.get("token") or "").strip()}
        sdir = str(cfg.get("server_dir") or "").strip()
        repo_root = _find_repo_root()
        if sdir and repo_root:
            spath = repo_root / sdir / "server" / "mcp_server.py"
            if spath.is_file():
                return {"mode": "local", "server_path": str(spath)}
    return None


def _get_connection(domain: str = "own") -> Optional[Dict[str, str]]:
    if domain in ("", "own", OWN_SERVER_DIR):
        return _get_own_connection()
    return _get_experimental_connection(domain)


def _resolve_wrapper_path() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "mcp_server_wrapper.py"

def _sys_exec() -> str:
    py = os.environ.get("HANDAAS_MCP_PYTHON", "").strip()
    if py:
        return py
    repo_root = _find_repo_root()
    if repo_root:
        venv_py = repo_root / "mcp_env" / "bin" / "python"
        if venv_py.is_file():
            return str(venv_py)
    return sys.executable or "python3"


def _plain(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def _extract_result(res: Any) -> Any:
    raw = _plain(res)
    if isinstance(raw, dict):
        sc = raw.get("structuredContent")
        if sc is not None:
            return sc
        for blk in raw.get("content") or []:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                try:
                    return json.loads(txt)
                except Exception:
                    return {"text": txt}
    return raw


def _as_result(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _is_err(res: Any) -> bool:
    return isinstance(res, dict) and "_error" in res


def _text(v: Any, limit: int = 0) -> str:
    if v in (None, "", [], {}):
        return ""
    s = " ".join(str(v).split())
    return s[:limit] if limit and len(s) > limit else s


def _int_val(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _pick_int(d: Mapping[str, Any], *keys: str) -> int:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            iv = _int_val(d[k])
            if iv is not None:
                return iv
    return 0


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_result(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, Mapping):
        for k in ("punishmentList", "anomalyList", "resultList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, Mapping):
                for sub_k in ("punishmentList", "anomalyList", "resultList", "items", "list"):
                    sv = v.get(sub_k)
                    if isinstance(sv, list):
                        return [x for x in sv if isinstance(x, dict)]
    return []


DEFAULT_PRODUCT_QPS = 5.0

_TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "news_bigdata_business_anomalies": ("66a248f381d41651f2689d95",),
    "news_bigdata_litigation_risk_profile": ("66bb1aa834d3cd3e43928163",),
    "news_bigdata_penalties": ("66a24a59515324c521d6610d",),
}


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


def _product_keys_for_tool(tool: str) -> tuple[str, ...]:
    return _TOOL_PRODUCT_IDS.get(tool) or (tool,)


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


class _SiblingClient:
    """Scoped cross-MCP client for news-mcp-server."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._tools: Dict[str, set[str]] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "_SiblingClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._stack.__aexit__(*exc)
        except BaseException:
            pass
        self._sessions.clear()

    async def ensure(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_locked(domain)

    async def _ensure_locked(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                hc = await self._stack.enter_async_context(
                    httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wp = _resolve_wrapper_path()
                wrapper_args = [str(wp), str(spath)]
                params = StdioServerParameters(command=_sys_exec(), args=wrapper_args, env=local_stdio_env(), cwd=cwd)
                streams = await self._stack.enter_async_context(stdio_client(params))
                r, w, *_ = streams
            session = await self._stack.enter_async_context(ClientSession(r, w))
            await session.initialize()
            tlist = _plain(await session.list_tools())
            self._tools[domain] = {str(t.get("name")) for t in (tlist.get("tools") or []) if isinstance(t, dict) and t.get("name")}
            self._sessions[domain] = session
            return session
        except Exception:
            return None

    async def call(self, domain: str, tool: str, args: Dict[str, Any], *, timeout: int = 45) -> Any:
        if tool in PRUNED_TOOLS:
            return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
        if tool in OWN_ALLOWED_TOOLS:
            target_domain = "own"
        elif _allow_experimental_cross_mcp():
            target_domain = domain
        else:
            return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
        sess = await self.ensure(target_domain)
        if sess is None:
            return {"_error": f"{OWN_SERVER_DIR} MCP 不可用"}
        if self._tools.get(target_domain) and tool not in self._tools[target_domain]:
            return {"_error": f"{OWN_SERVER_DIR}:{tool} 未注册"}
        try:
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(tool))
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


def _extract_dual_evidence(
    lt_raw: Any,
    pen_raw: Any,
    anom_raw: Any,
    *,
    months: int = 12,
) -> Dict[str, Any]:
    """Run risk_time_split and extract concise Current-12m vs Historical evidence samples."""
    import risk_time_split as _rts

    lt_obj = _as_result(lt_raw) if not _is_err(lt_raw) else {}
    lp = lt_obj.get("profile") if isinstance(lt_obj, Mapping) and isinstance(lt_obj.get("profile"), Mapping) else (lt_obj if isinstance(lt_obj, Mapping) else {})
    pen_obj = _as_result(pen_raw) if not _is_err(pen_raw) else {}
    anom_obj = _as_result(anom_raw) if not _is_err(anom_raw) else {}

    dual = _rts.analyze_risk_bundle_dual(
        litigation_profile=lp if isinstance(lp, Mapping) else None,
        penalties=pen_obj if isinstance(pen_obj, (Mapping, list)) else None,
        anomalies=anom_obj if isinstance(anom_obj, (Mapping, list)) else None,
        months=months,
    )

    enf_list = lp.get("enforcementList") if isinstance(lp, Mapping) and isinstance(lp.get("enforcementList"), list) else []
    enf_sp = _rts.split_records_by_recency(
        enf_list, ("efCaseCreateTime", "caseCreateTime", "publishDate"),
        case_no_keys=("efCaseNumberDetail", "caseNumber"), months=months,
    )
    jd_list = lp.get("jdList") if isinstance(lp, Mapping) and isinstance(lp.get("jdList"), list) else []
    jd_sp = _rts.split_records_by_recency(
        jd_list, ("jdPublishDate", "publishDate"), case_no_keys=("jdCaseNumber",), months=months,
    )
    ca_list = lp.get("caList") if isinstance(lp, Mapping) and isinstance(lp.get("caList"), list) else []
    ca_sp = _rts.split_records_by_recency(ca_list, ("caPublishDate", "publishDate"), months=months)
    kt_list = lp.get("caKaitingList") if isinstance(lp, Mapping) and isinstance(lp.get("caKaitingList"), list) else []
    kt_sp = _rts.split_records_by_recency(
        kt_list, ("caPublishDate", "hearingDate", "publishDate"),
        case_no_keys=("caRelatedCaseNumber", "relatedCaseNumber"), months=months,
    )

    pen_items = _first_list(pen_obj)
    pen_sp = _rts.split_records_by_recency(
        pen_items, ("punishDecisionDate", "decisionDate", "publishDate"), months=months,
    )
    anom_items = _first_list(anom_obj)
    anom_sp = _rts.split_records_by_recency(
        anom_items, ("createDate", "putDate"), remove_keys=("removeDate",), status_keys=("removeReason",), months=months,
    )

    def _fmt_enf(items: Sequence[Mapping[str, Any]], bucket: str) -> List[Dict[str, str]]:
        return [
            {
                "date": _text(x.get("efCaseCreateTime") or x.get("_risk_date"), limit=10) or "-",
                "case_no": _text(x.get("efCaseNumberDetail") or x.get("caseNumber")) or "-",
                "bucket": bucket,
            }
            for x in sorted(items, key=lambda r: str(r.get("_risk_date") or ""), reverse=True)[:10]
        ]

    def _fmt_jd(items: Sequence[Mapping[str, Any]], bucket: str) -> List[Dict[str, str]]:
        return [
            {
                "date": _text(x.get("jdPublishDate") or x.get("_risk_date"), limit=10) or "-",
                "case_no": _text(x.get("jdCaseNumber")) or "-",
                "bucket": bucket,
            }
            for x in sorted(items, key=lambda r: str(r.get("_risk_date") or ""), reverse=True)[:10]
        ]

    def _fmt_ca(items: Sequence[Mapping[str, Any]], bucket: str) -> List[Dict[str, str]]:
        return [
            {
                "date": _text(x.get("caPublishDate") or x.get("_risk_date"), limit=10) or "-",
                "ca_type": _text(x.get("caType")) or "-",
                "case_no": _text(x.get("caRelatedCaseNumber")) or "-",
                "bucket": bucket,
            }
            for x in sorted(items, key=lambda r: str(r.get("_risk_date") or ""), reverse=True)[:10]
        ]

    def _fmt_pen(items: Sequence[Mapping[str, Any]], bucket: str) -> List[Dict[str, str]]:
        return [
            {
                "date": _text(p.get("punishDecisionDate") or p.get("punishDate") or p.get("decisionDate") or p.get("_risk_date"), limit=10) or "-",
                "authority": _text(p.get("punishAuthority") or p.get("department")) or "-",
                "type": _text(p.get("punishType")) or "-",
                "doc_no": _text(p.get("punishId")) or "-",
                "content": _text(p.get("punishContent") or p.get("illegalFact") or p.get("punishType"), limit=80) or "-",
                "bucket": bucket,
            }
            for p in sorted(items, key=lambda r: str(r.get("_risk_date") or ""), reverse=True)[:10]
        ]

    def _fmt_anom(items: Sequence[Mapping[str, Any]], bucket: str) -> List[Dict[str, Any]]:
        return [
            {
                "date": _text(a.get("createDate") or a.get("putDate") or a.get("inDate") or a.get("_risk_date"), limit=10) or "-",
                "remove_date": _text(a.get("removeDate") or a.get("outDate"), limit=10) or "",
                "authority": _text(a.get("createAuthority") or a.get("putDepartment")) or "-",
                "reason": _text(a.get("createReason") or a.get("putReason") or a.get("reason"), limit=80) or "-",
                "removed": bool(str(a.get("removeDate") or a.get("outDate") or "").strip() not in ("", "-", "null", "None")),
                "bucket": bucket,
            }
            for a in sorted(items, key=lambda r: str(r.get("_risk_date") or ""), reverse=True)[:10]
        ]

    return {
        "risk_dual_track": dual,
        "enforcement_current_samples": _fmt_enf(enf_sp["current"], "当前/近12月"),
        "enforcement_historical_samples": _fmt_enf(enf_sp["historical"], "历史>12月"),
        "judgment_current_samples": _fmt_jd(jd_sp["current"], "当前/近12月"),
        "judgment_historical_samples": _fmt_jd(jd_sp["historical"], "历史>12月"),
        "ca_current_samples": _fmt_ca(ca_sp["current"], "当前/近12月"),
        "hearing_current_samples": _fmt_ca(kt_sp["current"], "当前/近12月"),
        "penalties_current_samples": _fmt_pen(pen_sp["current"], "当前/近12月"),
        "penalties_historical_samples": _fmt_pen(pen_sp["historical"], "历史>12月"),
        "anomalies_current_samples": _fmt_anom(anom_sp["current"], "当前在列/近12月"),
        "anomalies_historical_samples": _fmt_anom(anom_sp["historical"], "历史已移出"),
    }


async def _probe_async(enterprise: str) -> Dict[str, Any]:
    errors: List[str] = []
    async with _SiblingClient(["own"]) as cli:
        lt_res, pen_res, anom_res = await asyncio.gather(
            cli.call("own", "news_bigdata_litigation_risk_profile", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("own", "news_bigdata_penalties", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("own", "news_bigdata_business_anomalies", {"matchKeyword": enterprise, "keywordType": "name"}),
        )
        for lbl, r in (("诉讼画像", lt_res), ("行政处罚", pen_res), ("经营异常", anom_res)):
            if _is_err(r):
                errors.append(f"{lbl}探测失败: {r.get('_error')}")

        lt = _as_result(lt_res) if not _is_err(lt_res) else {}
        lp = lt.get("profile") if isinstance(lt, Mapping) and isinstance(lt.get("profile"), Mapping) else (lt if isinstance(lt, Mapping) else {})

        pen_obj = _as_result(pen_res) if not _is_err(pen_res) else {}
        anom_obj = _as_result(anom_res) if not _is_err(anom_res) else {}
        pen_items = _first_list(pen_obj)
        anom_items = _first_list(anom_obj)
        pen_total = max(len(pen_items), _pick_int(pen_obj, "punishmentCount", "total") if isinstance(pen_obj, Mapping) else 0)
        anom_total = max(len(anom_items), _pick_int(anom_obj, "anomalyCount", "total") if isinstance(anom_obj, Mapping) else 0)

        dual_bundle = _extract_dual_evidence(lt_res, pen_res, anom_res, months=12)

        pen_samples = (dual_bundle["penalties_current_samples"] + dual_bundle["penalties_historical_samples"])[:8]
        anom_samples = (dual_bundle["anomalies_current_samples"] + dual_bundle["anomalies_historical_samples"])[:8]

        judicial = {
            "enforcement": _pick_int(lp, "enforcementTotal", "executedCount", "bzxrCount"),
            "dishonest": _pick_int(lp, "edTotal", "dishonestCount", "sxCount"),
            "limited": _pick_int(lp, "limitedTotal", "limitHighCount", "xgCount"),
            "hearings": _pick_int(lp, "caKaitingTotal", "courtCount", "ktggCount"),
            "judgements": _pick_int(lp, "jdTotal", "judgementCount", "cpwsCount"),
            "court_announcements": _pick_int(lp, "caTotal", "announcementCount"),
        }

        return {
            "enterprise": enterprise,
            "probed": len(errors) < 3,
            "judicial": judicial,
            "penalties_count": pen_total,
            "penalties_samples": pen_samples,
            "anomalies_count": anom_total,
            "anomalies_samples": anom_samples,
            "risk_dual_track": dual_bundle["risk_dual_track"],
            "dual_samples": {
                "enforcement_current": dual_bundle["enforcement_current_samples"],
                "enforcement_historical": dual_bundle["enforcement_historical_samples"],
                "judgment_current": dual_bundle["judgment_current_samples"],
                "judgment_historical": dual_bundle["judgment_historical_samples"],
                "ca_current": dual_bundle["ca_current_samples"],
                "hearing_current": dual_bundle["hearing_current_samples"],
                "penalties_current": dual_bundle["penalties_current_samples"],
                "penalties_historical": dual_bundle["penalties_historical_samples"],
                "anomalies_current": dual_bundle["anomalies_current_samples"],
                "anomalies_historical": dual_bundle["anomalies_historical_samples"],
            },
            "errors": errors[:6],
        }


def build_dry_run_risk_probe(enterprise: str) -> Dict[str, Any]:
    """Deterministic offline sample probe with realistic Current-12m vs Historical dual-track split."""
    import datetime as _dt
    today = _dt.date.today()
    cur_date_1 = (today - _dt.timedelta(days=45)).isoformat()
    cur_date_2 = (today - _dt.timedelta(days=110)).isoformat()
    hist_date_1 = (today - _dt.timedelta(days=520)).isoformat()
    hist_date_2 = (today - _dt.timedelta(days=760)).isoformat()

    fake_lit = {
        "edTotal": 0,
        "limitedTotal": 0,
        "enforcementTotal": 2,
        "enforcementList": [
            {"efCaseCreateTime": hist_date_1, "efCaseNumberDetail": f"({hist_date_1[:4]})京0108执1024号"},
            {"efCaseCreateTime": hist_date_2, "efCaseNumberDetail": f"({hist_date_2[:4]})京0108执0388号"},
        ],
        "jdTotal": 4,
        "jdList": [
            {"jdPublishDate": cur_date_1, "jdCaseNumber": f"({cur_date_1[:4]})京0108民初4211号"},
            {"jdPublishDate": hist_date_1, "jdCaseNumber": f"({hist_date_1[:4]})京0108民初1902号"},
        ],
        "caTotal": 2,
        "caList": [
            {"caPublishDate": cur_date_2, "caType": "起诉状副本及开庭传票"},
        ],
        "caKaitingTotal": 2,
        "caKaitingList": [
            {"caPublishDate": cur_date_2, "caRelatedCaseNumber": f"({cur_date_2[:4]})京0108民初4211号", "caType": "开庭公告"},
        ],
    }
    fake_pen = {
        "punishmentCount": 1,
        "punishmentList": [
            {
                "punishDecisionDate": hist_date_1,
                "punishAuthority": "市市场监督管理局",
                "punishType": "广告合规",
                "punishId": "京市监处罚〔2025〕0108号",
                "punishContent": "宣传用语不规范行政处罚（样例）",
            }
        ],
    }
    fake_anom = {
        "anomalyCount": 1,
        "anomalyList": [
            {
                "createDate": hist_date_2,
                "removeDate": hist_date_1,
                "createAuthority": "市市场监督管理局",
                "createReason": "登记住所无法联系（样例）",
                "removeReason": "依法办理住所变更登记后移出",
            }
        ],
    }
    dual_bundle = _extract_dual_evidence(fake_lit, fake_pen, fake_anom, months=12)
    return {
        "enterprise": enterprise,
        "probed": True,
        "judicial": {
            "enforcement": 2,
            "dishonest": 0,
            "limited": 0,
            "hearings": 2,
            "judgements": 4,
            "court_announcements": 2,
        },
        "penalties_count": 1,
        "penalties_samples": dual_bundle["penalties_current_samples"] + dual_bundle["penalties_historical_samples"],
        "anomalies_count": 1,
        "anomalies_samples": dual_bundle["anomalies_current_samples"] + dual_bundle["anomalies_historical_samples"],
        "risk_dual_track": dual_bundle["risk_dual_track"],
        "dual_samples": {
            "enforcement_current": dual_bundle["enforcement_current_samples"],
            "enforcement_historical": dual_bundle["enforcement_historical_samples"],
            "judgment_current": dual_bundle["judgment_current_samples"],
            "judgment_historical": dual_bundle["judgment_historical_samples"],
            "ca_current": dual_bundle["ca_current_samples"],
            "hearing_current": dual_bundle["hearing_current_samples"],
            "penalties_current": dual_bundle["penalties_current_samples"],
            "penalties_historical": dual_bundle["penalties_historical_samples"],
            "anomalies_current": dual_bundle["anomalies_current_samples"],
            "anomalies_historical": dual_bundle["anomalies_historical_samples"],
        },
        "errors": [],
    }


def probe_risk_corroboration(enterprise: str) -> Dict[str, Any]:
    """Synchronously probe news-mcp-server judicial/regulatory tools with Current vs Historical dual-track split."""
    if not enterprise or enterprise == "-":
        return {"enterprise": "", "probed": False, "judicial": {}, "penalties_count": 0, "anomalies_count": 0, "risk_dual_track": {}, "dual_samples": {}, "errors": []}
    try:
        return asyncio.run(_probe_async(enterprise))
    except Exception as exc:
        return {
            "enterprise": enterprise,
            "probed": False,
            "judicial": {},
            "penalties_count": 0,
            "anomalies_count": 0,
            "risk_dual_track": {},
            "dual_samples": {},
            "errors": [f"司法与监管公开记录核对异常: {exc}"],
        }
