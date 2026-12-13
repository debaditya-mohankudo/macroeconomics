"""Walk .claude/skills/stock-tracker/stock-tracker-process-domain.json for one run.

The process graph already encodes the run sequence (`precedes` edges), which
steps are skipped when (`gated_by` edges + gate `condition`s), which MCP tool
covers each step, and which steps one call covers (`same_call_as`). This
module evaluates that graph against a stock's config + prior DB state and
answers "what is the next step?" -- so the skill asks the graph instead of
re-deriving order and skip rules from prose.

Stateless by design: the caller passes the step ids it has finished (`done`);
nothing about a run is persisted. Gates it cannot decide mechanically (a
"latest published quarter" needs a web lookup; quarter labels aren't uniform
across DBs) resolve to None and surface as `unresolved` steps for the caller
to decide, never silently guessed.
"""
import json
import os
from datetime import date, datetime
from graphlib import TopologicalSorter
from urllib.parse import parse_qs, urlparse

from stock_tracker.utils.db_init import init_db, load_config, read_prior_state
from stock_tracker.utils.trading_calendar import should_skip
from stock_tracker.utils.trading_date import effective_trading_datetime, market_close
from stock_tracker.utils.update_run import US_EXCHANGES

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
PROCESS_GRAPH = os.path.join(
    REPO_ROOT, ".claude", "skills", "stock-tracker", "stock-tracker-process-domain.json"
)

DOMAIN_GRAPH = os.path.join(
    REPO_ROOT, ".claude", "skills", "stock-tracker", "stock-tracker-domain.json"
)

# What a gate's condition being true means lives in the graph (`polarity` on
# each gate node, `gate_mode` on a multi-gate step) -- see meta.gate_polarity.
POLARITIES = ("enabling", "blocking", "annotation")

FORECAST_MAX_AGE_DAYS = 7


def load_graph(path: str = PROCESS_GRAPH) -> dict:
    with open(path) as f:
        return json.load(f)


def load_domain(path: str = DOMAIN_GRAPH) -> dict | None:
    """The vocabulary graph, or None if it can't be read -- it is context for a
    step, so a missing or malformed file must never break the walk."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def term_context(domain: dict | None, term_ids: list[str]) -> list[dict]:
    """Definition + relations for each named term. Unknown terms are omitted."""
    if not domain:
        return []
    terms, relations = domain.get("terms", {}), domain.get("relations", [])
    out = []
    for tid in term_ids:
        term = terms.get(tid)
        if not term:
            continue
        out.append({
            "term": tid,
            "definition": term.get("definition"),
            "relations": [
                {k: r[k] for k in ("subject", "predicate", "object", "note") if k in r}
                for r in relations if tid in (r.get("subject"), r.get("object"))
            ],
        })
    return out


def step_order(graph: dict) -> list[str]:
    """Steps in run order: toposort of `precedes` edges.

    A gate that sits mid-sequence (step_1 -> gate_already_covered -> step_2)
    has an incoming `precedes` but only a `gated_by` out; treat that gated_by
    as the continuation so the step after it is ordered too.
    """
    nodes, edges = graph["nodes"], graph["edges"]
    has_incoming_precedes = {e["to"] for e in edges if e["type"] == "precedes"}
    ts = TopologicalSorter({n: set() for n in nodes})
    for e in edges:
        if e["type"] == "precedes" or (
            e["type"] == "gated_by" and e["from"] in has_incoming_precedes
        ):
            ts.add(e["to"], e["from"])
    return [n for n in ts.static_order() if nodes[n]["type"] == "step"]


def _fno_symbol_ok(cfg: dict) -> bool:
    if not cfg.get("fno") or cfg.get("exchange") != "NSE":
        return False
    return bool(parse_qs(urlparse(cfg.get("nse_url") or "").query).get("symbol"))


def evaluate_gates(cfg: dict, state: dict, now: datetime | None) -> dict[str, dict]:
    """gate id -> {holds: True|False|None, detail: str}. None = needs a human/web call."""
    exchange = cfg.get("exchange", "NSE")
    eff = effective_trading_datetime(now, exchange=exchange)
    today = (now.date() if now else date.today())

    skip, skip_reason = should_skip(today, exchange=exchange)
    prior_ckpt = (state.get("prior_checkpoint") or {}).get("date")
    kg = cfg.get("knowledge_graph")
    sf_q = (state.get("prior_sector_forecast") or {}).get("quarter")
    sh_q = (state.get("prior_shareholding") or {}).get("quarter")
    q_q = (state.get("prior_quarterly") or {}).get("quarter")
    af_date = (state.get("prior_forecast") or {}).get("date")

    if af_date:
        age = (eff.date() - date.fromisoformat(af_date[:10])).days
        forecast_stale = age > FORECAST_MAX_AGE_DAYS
        forecast_detail = f"prior_forecast.date={af_date} ({age}d old, limit {FORECAST_MAX_AGE_DAYS})"
    else:
        forecast_stale, forecast_detail = True, "no prior_forecast row"

    # eff sits at/after close unless a live session is in progress
    closed = eff.time() >= market_close(exchange)

    return {
        "gate_weekend_holiday": {"holds": skip, "detail": skip_reason or f"{today} is a trading day"},
        "gate_already_covered": {
            "holds": prior_ckpt is not None and prior_ckpt[:10] == eff.date().isoformat(),
            "detail": f"prior_checkpoint.date={prior_ckpt}, effective_trading_date={eff.date()}",
        },
        "gate_market_closed": {"holds": closed, "detail": f"exchange={exchange}, close={market_close(exchange)}"},
        "gate_nse_listed": {
            "holds": exchange == "NSE" and not str(cfg.get("yf_ticker", "")).endswith(".BO"),
            "detail": f"exchange={exchange}, yf_ticker={cfg.get('yf_ticker')}",
        },
        "gate_us_listed": {"holds": exchange in US_EXCHANGES, "detail": f"exchange={exchange}"},
        "gate_has_disclosed_shareholding": {
            "holds": exchange not in US_EXCHANGES,
            "detail": f"exchange={exchange} ({'no' if exchange in US_EXCHANGES else 'has a'} shareholding-pattern filing)",
        },
        "gate_fno_eligible": {"holds": _fno_symbol_ok(cfg), "detail": f"fno={cfg.get('fno')}, nse_url symbol parseable"},
        "gate_has_sector": {"holds": bool(cfg.get("sector")), "detail": "cfg.sector set" if cfg.get("sector") else "no cfg.sector"},
        "gate_sector_forecast_stale": {
            "holds": None,
            "detail": f"prior_sector_forecast.quarter={sf_q!r}; compare to the current quarter (labels vary across DBs, e.g. '2026-Q3' vs 'FY27-Q2')",
        },
        "gate_has_knowledge_graph": {
            "holds": bool(kg) and os.path.exists(os.path.join(REPO_ROOT, os.path.expanduser(kg))),
            "detail": f"cfg.knowledge_graph={kg!r}",
        },
        "gate_distribution_with_trigger": {
            "holds": cfg.get("thesis_mode") == "distribution_watch" and bool(cfg.get("accumulation_trigger")),
            "detail": f"thesis_mode={cfg.get('thesis_mode')}, accumulation_trigger set={bool(cfg.get('accumulation_trigger'))}",
        },
        "gate_shareholding_stale": {
            "holds": None,
            "detail": f"prior_shareholding.quarter={sh_q!r}; stale if a new quarter's filing is out",
        },
        "gate_quarterly_stale": {
            "holds": None,
            "detail": f"prior_quarterly.quarter={q_q!r}; needs the latest published quarter (web lookup)",
        },
        "gate_forecast_stale": {"holds": forecast_stale, "detail": forecast_detail},
    }


def gate_polarities(graph: dict) -> dict[str, str]:
    """gate id -> polarity, read from the graph. A gate without a valid one is an
    error: guessing a default would silently run or skip steps."""
    out = {}
    for gid, node in graph["nodes"].items():
        if node["type"] != "gate":
            continue
        pol = node.get("polarity")
        if pol not in POLARITIES:
            raise ValueError(f"gate {gid} has polarity {pol!r}; expected one of {POLARITIES}")
        out[gid] = pol
    return out


def _step_gates(graph: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for e in graph["edges"]:
        if e["type"] == "gated_by":
            out.setdefault(e["to"], []).append(e["from"])
    return out


def _same_call_groups(graph: dict) -> list[set[str]]:
    groups: list[set[str]] = []
    for e in graph["edges"]:
        if e["type"] != "same_call_as":
            continue
        pair = {e["from"], e["to"]}
        merged = [g for g in groups if g & pair]
        for g in merged:
            groups.remove(g)
            pair |= g
        groups.append(pair)
    return groups


def plan_run(graph: dict, gates: dict[str, dict], done: set[str]) -> list[dict]:
    """One row per step in run order with state done|skipped|pending|unresolved."""
    nodes = graph["nodes"]
    step_gates = _step_gates(graph)
    order = step_order(graph)
    polarity = gate_polarities(graph)
    unevaluated = [g for g in polarity if g not in gates]
    if unevaluated:
        raise ValueError(f"graph gates with no evaluation: {unevaluated}")

    for group in _same_call_groups(graph):
        if group & done:
            done = done | group

    # A blocking gate that holds skips its target and everything after it.
    blocked_from: dict[str, str] = {}
    for gid in (g for g, pol in polarity.items() if pol == "blocking"):
        if gates[gid]["holds"]:
            targets = [s for s, gs in step_gates.items() if gid in gs]
            if targets:
                first = min(order.index(t) for t in targets)
                for s in order[first:]:
                    blocked_from.setdefault(s, gid)

    rows = []
    for sid in order:
        node = nodes[sid]
        row = {
            "id": sid, "label": node["label"], "mcp_tool": node.get("mcp_tool"),
            "doc_ref": node.get("doc_ref"), "writes": node.get("writes"),
        }
        if node.get("manual_only"):
            row["manual_only"] = node["manual_only"]
        notes = [
            f"{g}: {gates[g]['detail']} -> {gates[g]['holds']}"
            for g in step_gates.get(sid, []) if polarity[g] == "annotation"
        ]
        if notes:
            row["notes"] = notes

        if sid in blocked_from:
            row.update(state="skipped", reason=f"{blocked_from[sid]}: {gates[blocked_from[sid]]['detail']}")
        elif sid in done:
            row["state"] = "done"
        else:
            enabling = [g for g in step_gates.get(sid, []) if polarity[g] == "enabling"]
            holds = [gates[g]["holds"] for g in enabling]
            row["gates"] = {g: gates[g] for g in enabling}
            combine_any = node.get("gate_mode") == "any"
            if not enabling:
                row["state"] = "pending"
            elif combine_any and True in holds:
                row["state"] = "pending"
            elif not combine_any and False in holds:
                failing = next(g for g in enabling if gates[g]["holds"] is False)
                row.update(state="skipped", reason=f"{failing}: {gates[failing]['detail']}")
            elif None in holds:
                row["state"] = "unresolved"
            elif combine_any:  # all False
                row.update(state="skipped", reason="; ".join(f"{g}: {gates[g]['detail']}" for g in enabling))
            else:
                row["state"] = "pending"
        rows.append(row)
    return rows


def summarize_plan(plan: list[dict]) -> dict:
    """Pending/unresolved step ids, plus skipped ids grouped by reason. Done steps
    are omitted (the caller passed them in)."""
    skipped: dict[str, list[str]] = {}
    for r in plan:
        if r["state"] == "skipped":
            skipped.setdefault(r["reason"], []).append(r["id"])
    return {
        "pending": [r["id"] for r in plan if r["state"] == "pending"],
        "unresolved": [r["id"] for r in plan if r["state"] == "unresolved"],
        "skipped": skipped,
    }


def resolve_trading_date(now: datetime | None, exchange: str) -> tuple[date, str | None]:
    """The session a run at `now` is for, plus a note when that is not the wall-clock day.

    A run is keyed to the trading date it analyses, not the day it is run: a
    weekend, a holiday or a pre-open run resolves to the last real session
    (trading_date.effective_trading_datetime), so nothing is skipped and
    gate_already_covered is what stops a duplicate.
    """
    trading_date = effective_trading_datetime(now, exchange=exchange).date()
    wall_date = now.date() if now else date.today()
    if trading_date == wall_date:
        return trading_date, None
    return trading_date, (
        f"run is keyed to the trading date, not the day it is run: "
        f"{wall_date} resolves to the {exchange} session of {trading_date}"
    )


def next_step(slug: str, done: list[str] | None = None, now: datetime | None = None) -> dict:
    cfg = load_config(slug)
    db = init_db(cfg["db_path"])
    state = read_prior_state(db)
    db.close()
    graph = load_graph()
    gates = evaluate_gates(cfg, state, now)
    plan = plan_run(graph, gates, set(done or []))
    nxt = next((r for r in plan if r["state"] in ("pending", "unresolved")), None)
    trading_date, note = resolve_trading_date(now, cfg.get("exchange", "NSE"))
    if nxt:
        refs = graph["nodes"][nxt["id"]].get("refers_to_term") or []
        terms = term_context(load_domain(), refs)
        if terms:
            nxt = {**nxt, "terms": terms}
    result = {
        "status": "success",
        "slug": slug,
        "trading_date": trading_date.isoformat(),
        "next": nxt,
        "finished": nxt is None,
        **summarize_plan(plan),
    }
    if note:
        result["note"] = note
    return result
