"""Date-keyed metric store for ontology / knowledge-graph nodes.

The graph JSON files own the *vocabulary* (node definitions, typed edges) and
the *interpretation* (watch_next's `read` / `cross_read` / `caveat` prose).
They are a poor home for the numbers those reads are built on: a watch_next
holds exactly one session, so history lives only in git, and a node that
needs a series ends up hand-rolling one as sibling JSON keys (which is what
india-market-open's fii_derivative_positioning was doing, 09-25..09-30).

This module is where the numbers go instead, keyed by
(node_id, metric, as_of, source). `graph_file` is a derived owner column (see
`node_owner`), never part of the key, so one figure cannot be stored twice under
two graphs. Reads stay in the JSON and cite their metrics; the series is a query.

Deliberately NOT the same thing as factor_snapshots.db: that stores the
*binarised* 0/1 evidence and the probability inferred from it, which throws
the magnitude away. The intended chain is

    node_metrics (here)  ->  binary evidence  ->  factor_snapshots

so a threshold ("basis compression below +100 is bearish") can be calibrated
against stored numbers rather than re-judged each run.

`source` is part of the unique key on purpose: when two feeds disagree -- the
Brent $103 vs $97 split this graph hit on 2026-10-01 -- both rows are stored
with confidence='contested' rather than one being silently dropped.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

if not __package__:  # run by file path: the package is not installed, so add the repo root
    sys.path.append(str(Path(__file__).resolve().parents[2]))

from stock_tracker.utils import home

DEFAULT_DB = Path(home.data_path("graph_metrics.db")).expanduser()
FII_DII_DB = Path(home.data_path("fii_dii.db")).expanduser()

INDIA_OPEN = "ontology/india-market-open-signal-domain.json"
AI_CAPEX = "ontology/ai-capex-cycle-domain.json"
US_MACRO = "ontology/us-macro-domain.json"
US_OPEN = "ontology/us-market-open-signal-domain.json"
FED_HIKE = "ontology/fed-rate-hike-signal-domain.json"
FII_FLOWS = "ontology/fii-flows-domain.json"
KOSPI_OPEN = "ontology/kospi-open-signal-domain.json"

# Shared plug nodes are stored ONCE, under their owner graph (us-macro), and
# every other graph's skill queries that copy -- the same 'read the owner graph
# first' rule the external_plug links follow. A per-graph copy would let
# series() return two rows for one node/day (task:692bcb95).
PLUG_NODES = frozenset({"us_treasury_yields", "us_dollar_index", "crude_oil_price",
                        "gold_price", "fed_funds_rate", "us_term_premium",
                        "us_real_interest_rate", "corporate_credit_spreads"})

# confidence values; 'contested' marks a figure another source disagrees with
CONFIDENCE = ("primary", "secondary", "contested")

# One canonical name per quantity. (node_id, alias) -> canonical metric; upsert
# rewrites an alias so a drifted spelling lands on the same series.
METRIC_ALIASES = {
    ("usd_jpy", "usdjpy_close"): "usdjpy",
    ("usd_jpy", "close"): "usdjpy",
    ("us_treasury_yields", "us_10y_par"): "par_10y",
    ("us_treasury_yields", "us10y_live"): "y10",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS node_metrics (
    node_id     TEXT NOT NULL,
    metric      TEXT NOT NULL,
    as_of       TEXT NOT NULL,
    value       REAL,
    value_text  TEXT,
    unit        TEXT NOT NULL,
    source      TEXT NOT NULL,
    confidence  TEXT,
    captured_at TEXT NOT NULL,
    graph_file  TEXT NOT NULL,
    PRIMARY KEY (node_id, metric, as_of, source)
);
CREATE TABLE IF NOT EXISTS node_owner (
    node_id    TEXT PRIMARY KEY,
    graph_file TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS metric_cadence (
    node_id TEXT NOT NULL,
    metric  TEXT NOT NULL,
    cadence TEXT NOT NULL,
    PRIMARY KEY (node_id, metric)
);
CREATE INDEX IF NOT EXISTS idx_node_metrics_graph
    ON node_metrics(graph_file, node_id, as_of DESC);
CREATE INDEX IF NOT EXISTS idx_node_metrics_asof
    ON node_metrics(as_of DESC);
"""


def _is_legacy(con) -> bool:
    """True for the pre-node-keyed table, whose primary key led with graph_file."""
    cols = con.execute("PRAGMA table_info(node_metrics)").fetchall()
    return any(c[1] == "graph_file" and c[5] for c in cols)


def canonical_metric(node_id: str, metric: str) -> str:
    return METRIC_ALIASES.get((node_id, metric), metric)


def migrate_node_keyed(con) -> dict:
    """Rebuild the legacy table keyed (node_id, metric, as_of, source).
    Owner per node: its only graph; with several, the us-macro plug owner.
    Any other multi-graph node raises BEFORE anything is changed. Rows that
    collide after merging keep the newest captured_at. Caller backs up first."""
    old = con.execute("SELECT * FROM node_metrics").fetchall()
    graphs: dict[str, set] = {}
    for r in old:
        graphs.setdefault(r["node_id"], set()).add(r["graph_file"])
    owner = {}
    for n, g in graphs.items():
        if len(g) == 1:
            owner[n] = next(iter(g))
        elif US_MACRO in g:
            owner[n] = US_MACRO
        else:
            raise ValueError(f"{n!r} is stored under {sorted(g)} with no us-macro owner copy")
    merged: dict = {}
    clashes = 0
    for r in old:
        m = canonical_metric(r["node_id"], r["metric"])
        k = (r["node_id"], m, r["as_of"], r["source"])
        if k in merged:
            clashes += 1
            if r["captured_at"] <= merged[k][8]:
                continue
        merged[k] = (r["node_id"], m, r["as_of"], r["value"], r["value_text"], r["unit"],
                     r["source"], r["confidence"], r["captured_at"], owner[r["node_id"]])
    con.execute("ALTER TABLE node_metrics RENAME TO node_metrics_legacy")
    con.execute("DROP INDEX IF EXISTS idx_node_metrics_node")
    con.execute("DROP INDEX IF EXISTS idx_node_metrics_asof")
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO node_metrics (node_id, metric, as_of, value, value_text, unit,"
                    " source, confidence, captured_at, graph_file) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    list(merged.values()))
    con.executemany("INSERT INTO node_owner VALUES (?,?)", sorted(owner.items()))
    con.execute("DROP TABLE node_metrics_legacy")
    con.commit()
    return {"rows_before": len(old), "rows_after": len(merged), "collisions": clashes,
            "nodes": len(owner)}


def owner_for(con, node_id: str, hint: str | None = None) -> str:
    """The one graph a node's rows live under. Registered owner wins over any
    caller hint; first sight registers: plug node -> us-macro, else the hint,
    else the single ai-capex/other graph resolve_graph_file can name."""
    r = con.execute("SELECT graph_file FROM node_owner WHERE node_id = ?", (node_id,)).fetchone()
    if r:
        return r[0]
    g = US_MACRO if node_id in PLUG_NODES else (hint or resolve_graph_file(node_id))
    con.execute("INSERT OR IGNORE INTO node_owner VALUES (?,?)", (node_id, g))
    return g


def init_db(path: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    has = con.execute("SELECT 1 FROM sqlite_master WHERE name='node_metrics'").fetchone()
    if has and _is_legacy(con):
        shutil.copy2(path, path.with_name(path.name + ".bak-pre-node-keyed"))
        migrate_node_keyed(con)
    con.executescript(SCHEMA)
    con.commit()
    return con


def refresh_parquet(con, changed: bool | None = None) -> str | None:
    """Re-export node_metrics to the Parquet copy beside the live store, once per
    process, after its writes. SQLite stays the store; the copy is for analysis.

    Does nothing when `con` wrote nothing (`changed` overrides that, for a caller
    whose writes went through other connections) or is not on DEFAULT_DB, so a
    test's or a scratch database never spawns an export. Returns the error text,
    or None: the rows are already committed, so a failed copy never fails a load."""
    if not (con.total_changes > 0 if changed is None else changed):
        return None
    path = con.execute("PRAGMA database_list").fetchone()[2]
    if not path or Path(path).resolve() != DEFAULT_DB.resolve():
        return None
    mac = shutil.which("mac") or str(Path.home() / "bin" / "mac")
    try:
        p = subprocess.run([mac, "sqlite", "export_parquet", str(DEFAULT_DB), "node_metrics"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        err = f"{type(e).__name__}: {e}"
    else:
        if p.returncode == 0:
            return None
        err = (p.stderr.strip() or p.stdout.strip() or f"exit {p.returncode}")[-300:]
    print(f"warning: Parquet copy not refreshed: {err}", file=sys.stderr)
    return err


def known_metric(con, node_id: str, metric: str) -> bool:
    return con.execute("SELECT 1 FROM node_metrics WHERE node_id=? AND metric=? LIMIT 1",
                       (node_id, metric)).fetchone() is not None


def upsert(con, rows: list[dict], allow_new: bool = True) -> int:
    """Insert or replace metric rows. Each dict needs node_id, metric, as_of,
    unit, source; value and/or value_text; confidence optional. `graph_file` is
    only a first-sight hint: the registered owner always wins. Aliased metric
    names are rewritten to the canonical one; with allow_new=False a metric the
    node has never stored is rejected (the hand-entry path)."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload = []
    for r in rows:
        if r.get("value") is None and r.get("value_text") is None:
            raise ValueError(f"row has neither value nor value_text: {r}")
        conf = r.get("confidence", "primary")
        if conf not in CONFIDENCE:
            raise ValueError(f"bad confidence {conf!r}, expected one of {CONFIDENCE}")
        metric = canonical_metric(r["node_id"], r["metric"])
        if not allow_new and not known_metric(con, r["node_id"], metric):
            have = [x[0] for x in con.execute(
                "SELECT DISTINCT metric FROM node_metrics WHERE node_id=? ORDER BY metric", (r["node_id"],))]
            raise ValueError(f"unknown metric {metric!r} for {r['node_id']!r}; known: {have}"
                             " (pass --new-metric to introduce it)")
        payload.append((
            r["node_id"], metric, r["as_of"],
            r.get("value"), r.get("value_text"), r["unit"], r["source"],
            conf, r.get("captured_at", now), owner_for(con, r["node_id"], r.get("graph_file")),
        ))
    con.executemany(
        "INSERT OR REPLACE INTO node_metrics (node_id, metric,"
        " as_of, value, value_text, unit, source, confidence, captured_at, graph_file)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)", payload)
    con.commit()
    return len(payload)


def series(con, node_id: str, metric: str | None = None,
           graph_file: str | None = None, limit: int = 30) -> list[sqlite3.Row]:
    q = "SELECT * FROM node_metrics WHERE node_id = ?"
    args: list = [node_id]
    if metric:
        q += " AND metric = ?"
        args.append(canonical_metric(node_id, metric))
    if graph_file:
        q += " AND graph_file = ?"
        args.append(graph_file)
    q += " ORDER BY as_of DESC, metric LIMIT ?"
    args.append(limit)
    return con.execute(q, args).fetchall()


def _graph_scope(graph_file: str, col: str = "") -> tuple[str, list]:
    """SQL predicate for 'this graph's nodes': rows it owns plus rows of any node
    its JSON defines (a plug owned by us-macro still belongs in fed-hike's read)."""
    try:
        ids = sorted(graph_node_ids(graph_file))
    except OSError:
        ids = []
    return (f"({col}graph_file = ? OR {col}node_id IN (SELECT value FROM json_each(?)))",
            [graph_file, json.dumps(ids)])


def latest(con, graph_file: str, as_of: str | None = None) -> dict:
    """Every node's metrics for one session, shaped {node_id: {metric: value}}
    -- the form the graph JSON's watch_next `metrics` blocks mirror."""
    scope, sargs = _graph_scope(graph_file)
    if as_of is None:
        row = con.execute(f"SELECT MAX(as_of) a FROM node_metrics WHERE {scope}",
                          sargs).fetchone()
        as_of = row["a"] if row else None
        if as_of is None:
            return {}
    out: dict = {}
    for r in con.execute(
            "SELECT node_id, metric, value, value_text, unit, confidence FROM node_metrics"
            f" WHERE ({scope}) AND as_of = ? ORDER BY node_id, metric",
            [*sargs, as_of]):
        v = r["value"] if r["value"] is not None else r["value_text"]
        if r["confidence"] == "contested":
            v = {"value": v, "unit": r["unit"], "confidence": "contested"}
        out.setdefault(r["node_id"], {})[r["metric"]] = v
    return {"as_of": as_of, "nodes": out}


def _last_session(today: date) -> date:
    """Most recent NSE session strictly before `today` -- what a pre-open or
    post-close run is entitled to expect in the store (lag of one session is
    normal, see docs/graph_run_protocol.md section 2)."""
    from stock_tracker.utils.trading_calendar import should_skip
    d = today - timedelta(days=1)
    while should_skip(d, "NSE")[0]:
        d -= timedelta(days=1)
    return d


# load_bhavcopy's per-contract names, which carry the contract's expiry
CONTRACT_METRIC = re.compile(r"(?:nifty|banknifty|midcpnifty)_(\d{4}-\d{2}-\d{2})_(?:basis|oi|oi_chg)")


# `retired` = no loader or run updates the series any more: kept for history, never stale.
CADENCES = ("daily", "weekly", "monthly", "quarterly", "event", "retired")

# Days after the end of the period an as_of covers (see _period_end) before a
# series is overdue: one more period plus a publication lag. daily is not here:
# it is judged against the last NSE session. These are fixed counts, not release
# calendars, so a series can still be flagged a few days early or late.
OVERDUE_DAYS = {"weekly": 10, "monthly": 45, "quarterly": 135}

# (node_id regex, metric regex, days) for series published later than that
LAG_RULES = [
    (r"us_jobless_claims", r"initial|four_week_avg", 12),  # Saturday-dated, out the next Thursday
    (r"us_jobless_claims", r"continuing", 19),             # one week behind initial
    (r"us_inflation", r"core_pce_index", 70),              # BEA, end of the following month
    (r"us_jobs_data", r"jolts_openings", 75),              # BLS, five weeks after month end
]
_LAG_RULES = [(re.compile(n), re.compile(m), d) for n, m, d in LAG_RULES]

# (node_id regex, metric regex, cadence), first match wins, matched with
# fullmatch. `event` = a point-in-time snapshot or one-off print, never overdue.
CADENCE_RULES = [
    # prices first, so a node-wide rule below cannot silence them
    (r".*", r".*_(close|volume)", "daily"),
    (r"us_inflation", r"eci_.*", "quarterly"),
    (r"cftc_usd_positioning|comex_futures_positioning", r".*", "weekly"),
    (r"us_treasury_yields", r"cftc_.*", "weekly"),
    (r"us_jobless_claims|us_mortgage_rate", r".*", "weekly"),
    (r"dollar_funding_stress", r".*(swap_lines|swpt).*", "weekly"),
    (r"indian_overseas_fund_demand", r".*", "monthly"),
    (r"us_inflation|us_jobs_data|us_services_activity|us_shelter_inflation|ex_us_growth_surprise",
     r".*", "monthly"),
    (r".*", r".*(premarket|auction_stop|intraday|fv_implied|_z\d|hike_(prob|odds|pct)|hold_prob"
            r"|dec\d+_|oct28_).*", "event"),
    (r"hyperscaler_capex|neocloud_capex|lab_revenue_growth|vendor_financing|equity_issuance_ai"
     r"|ai_infra_debt_issuance|datacenter_.*|capex_to_operating_cash_flow|nvidia_datacenter_revenue"
     r"|ai_equity_multiple_premium|ai_equity_drawdown|gdp_nowcast|fed_hike_probability"
     r"|premarket_economic_data_release", r".*", "event"),
]
_CADENCE_RULES = [(re.compile(n), re.compile(m), c) for n, m, c in CADENCE_RULES]


def _infer_cadence(dates: list[str]) -> str | None:
    """Cadence from the median gap between stored as_of dates; None under 3
    dates or when the gap fits no band. Only a labelled fallback."""
    ds = sorted({date.fromisoformat(d) for d in dates})
    if len(ds) < 3:
        return None
    gaps = sorted((b - a).days for a, b in zip(ds, ds[1:]))
    g = gaps[len(gaps) // 2]
    return ("daily" if g <= 3 else "weekly" if 4 <= g <= 10 else "monthly" if 25 <= g <= 35
            else "quarterly" if 85 <= g <= 95 else None)


def cadence_for(con, node_id: str, metric: str) -> tuple[str | None, str]:
    """(cadence, source) for one series: a `set --cadence` override beats the
    static CADENCE_RULES, which beat inference from stored dates. (None, 'none')
    when nothing applies: reported as undeclared, never assumed daily."""
    r = con.execute("SELECT cadence FROM metric_cadence WHERE node_id=? AND metric=?",
                    (node_id, metric)).fetchone()
    if r:
        return r[0], "declared"
    for n, m, c in _CADENCE_RULES:
        if n.fullmatch(node_id) and m.fullmatch(metric):
            return c, "declared"
    c = _infer_cadence(_dates(con, node_id, metric))
    return (c, "inferred") if c else (None, "none")


def _dates(con, node_id: str, metric: str) -> list[str]:
    return [x[0] for x in con.execute(
        "SELECT as_of FROM node_metrics WHERE node_id=? AND metric=?", (node_id, metric))]


def _period_end(as_of: str, cadence: str) -> date:
    """Last day of the period a stored date covers. FRED dates monthly and
    quarterly series on the first day of the period; BLS, AMFI and ISM rows are
    dated at its end already."""
    d = date.fromisoformat(as_of)
    months = {"monthly": 1, "quarterly": 3}.get(cadence)
    if not months or d.day != 1:
        return d
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1) - timedelta(days=1)


def _overdue(node_id: str, metric: str, cadence: str, as_of: str, today: date) -> bool:
    days = next((d for n, m, d in _LAG_RULES if n.fullmatch(node_id) and m.fullmatch(metric)),
                OVERDUE_DAYS[cadence])
    return (today - _period_end(as_of, cadence)).days > days


def cadence_disagreements(con, rows: list[dict]) -> list[dict]:
    """The freshness rows whose declared cadence differs from the one their
    stored dates suggest, one per series, each with `inferred`."""
    out = {}
    for r in rows:
        key = (r["node_id"], r["metric"])
        if r["cadence_source"] != "declared" or key in out:
            continue
        c = _infer_cadence(_dates(con, *key))
        if c and c != r["cadence"]:
            out[key] = {**r, "inferred": c}
    return list(out.values())


def set_cadence(con, node_id: str, metric: str, cadence: str) -> None:
    if cadence not in CADENCES:
        raise ValueError(f"cadence must be one of {CADENCES}, got {cadence!r}")
    if not known_metric(con, node_id, canonical_metric(node_id, metric)):
        raise ValueError(f"no stored series {node_id}/{metric}")
    con.execute("INSERT OR REPLACE INTO metric_cadence VALUES (?,?,?)",
                (node_id, canonical_metric(node_id, metric), cadence))
    con.commit()


def freshness(con, graph_file: str | None = None, today: date | None = None,
              include_expired: bool = False) -> list[dict]:
    """One row per (graph_file, node_id, metric): newest as_of, its source and
    confidence, row count, `cadence` and `cadence_source` (declared | inferred |
    none), and `stale` = overdue for that cadence. Daily series are overdue when
    the newest as_of predates the last NSE session; weekly, monthly and
    quarterly ones by _overdue; `event` series never. A series with no cadence keeps the
    daily rule and reports cadence None, so the gap stays visible. Query this
    before any fallback fetch to see what is already stored. A futures contract
    that expired before that session can never update, so its metrics are left
    out unless `include_expired`."""
    today = today or date.today()
    expected = _last_session(today).isoformat()
    q = ("SELECT n.graph_file, n.node_id, n.metric, n.as_of, n.source, n.confidence, n.unit,"
         " (SELECT COUNT(*) FROM node_metrics c WHERE c.node_id = n.node_id AND c.metric = n.metric) n_rows"
         " FROM node_metrics n WHERE n.as_of = (SELECT MAX(as_of) FROM node_metrics m"
         "  WHERE m.node_id = n.node_id AND m.metric = n.metric)")
    args: list = []
    if graph_file:
        scope, args = _graph_scope(graph_file, "n.")
        q += f" AND {scope}"
    q += " ORDER BY n.graph_file, n.node_id, n.metric, n.source"
    out = []
    for r in con.execute(q, args):
        d = dict(r)
        contract = CONTRACT_METRIC.fullmatch(d["metric"])
        if contract and contract[1] < expected and not include_expired:
            continue
        d["expected"] = expected
        d["cadence"], d["cadence_source"] = cadence_for(con, d["node_id"], d["metric"])
        if d["cadence"] in ("event", "retired"):
            d["stale"] = False
        elif d["cadence"] in OVERDUE_DAYS:
            d["stale"] = _overdue(d["node_id"], d["metric"], d["cadence"], d["as_of"], today)
        else:
            d["stale"] = d["as_of"] < expected
        out.append(d)
    return out


# ---------------------------------------------------------------- loaders

# derived rows carry their own source so a WHERE on source alone separates
# them from the raw udiff_bhavcopy:<file> rows they were computed from
NEAR_MONTH_SRC = "derived:near_month"


def _d(iso: str) -> date:
    return date.fromisoformat(iso)


def _open_bhavcopy(path: Path):
    """UDiFF F&O bhavcopy, plain .csv or the .csv.zip NSE serves."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.endswith(".csv"))
            with z.open(name) as fh:
                yield from csv.DictReader(line.decode() for line in fh)
    else:
        with open(path, newline="", encoding="utf-8") as fh:
            yield from csv.DictReader(fh)


def load_bhavcopy(con, path: Path, graph_file: str = INDIA_OPEN) -> int:
    """nifty_futures_basis (FinInstrmTp 'IDF') and option_chain_positioning
    ('IDO') for one session. Basis is ClsPric - UndrlygPric, both of which the
    bhavcopy carries, so no separate cash-close source is needed.

    Emits two kinds of basis row, distinguishable by `source`:
    per-contract (`{sym}_{xpry}_basis`, source `udiff_bhavcopy:<file>`) and
    the derived near-month series (`{sym}_near_month_*`, source
    `derived:near_month`). The per-contract rows are the ground truth; the
    derived ones are what a cross-session distribution can actually query.
    """
    path = Path(path)
    src = f"udiff_bhavcopy:{path.name}"
    futs: dict[tuple[str, str], dict] = {}
    opts: dict[str, dict] = {}
    trad_dt = None

    for row in _open_bhavcopy(path):
        trad_dt = trad_dt or row["TradDt"]
        tp, sym = row["FinInstrmTp"], row["TckrSymb"]
        if tp == "IDF" and sym in ("NIFTY", "BANKNIFTY", "MIDCPNIFTY"):
            futs[(sym, row["XpryDt"])] = {
                "close": float(row["ClsPric"]),
                "cash": float(row["UndrlygPric"]),
                "oi": int(float(row["OpnIntrst"] or 0)),
                "oi_chg": int(float(row.get("ChngInOpnIntrst") or 0)),
            }
        elif tp == "IDO" and sym in ("NIFTY", "BANKNIFTY"):
            o = opts.setdefault((sym, row["XpryDt"]), {"ce": {}, "pe": {}, "ce_chg": {}, "pe_chg": {}})
            leg = "ce" if row["OptnTp"] == "CE" else "pe"
            strike = float(row["StrkPric"])
            o[leg][strike] = o[leg].get(strike, 0) + int(float(row["OpnIntrst"] or 0))
            o[leg + "_chg"][strike] = (o[leg + "_chg"].get(strike, 0)
                                       + int(float(row.get("ChngInOpnIntrst") or 0)))

    rows: list[dict] = []

    def add(node, metric, value, unit, source=None):
        rows.append({"graph_file": graph_file, "node_id": node, "metric": metric,
                     "as_of": trad_dt, "value": value, "unit": unit,
                     "source": source or src})

    # --- futures basis, per contract, nearest expiry first
    for (sym, xpry), d in sorted(futs.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        add("nifty_futures_basis", f"{sym.lower()}_{xpry}_basis",
            round(d["close"] - d["cash"], 2), "index_points")
        add("nifty_futures_basis", f"{sym.lower()}_{xpry}_oi", d["oi"], "contracts")
        add("nifty_futures_basis", f"{sym.lower()}_{xpry}_oi_chg", d["oi_chg"], "contracts")

    # --- near-month basis, DERIVED, one continuous series per symbol
    #
    # Per-contract metric names carry the expiry, so no single metric name
    # spans a range: ~60 names over a year, none of them a series. These
    # three metrics are the series, derived here -- in the same pass, off the
    # same `futs` dict -- so they cannot drift from the per-contract rows the
    # way a later reconciliation pass over stored rows could.
    #
    # Near month is the nearest expiry STRICTLY AFTER TradDt, the same rule
    # the option chain uses below and for the same reason: on an expiry day
    # min(XpryDt) is a contract converging to settlement, whose basis is
    # mechanical (2026-09-29's NIFTY 09-29 basis is -28.4) and not comparable
    # with the next session's positioning (10-27: +149.5 -> +86.85).
    #
    # The roll is published, not smoothed: near_month_expiry changes visibly
    # when the series rolls, and days_to_expiry makes basis magnitude
    # readable against its own time decay. The per-contract rows above stay
    # the auditable ground truth -- a roll-adjusted spliced series would
    # bury the discontinuity in a number nothing can reconstruct.
    for sym in sorted({s for s, _ in futs}):
        forward = sorted(x for s, x in futs if s == sym and x > trad_dt)
        if not forward:
            continue  # only a settling contract -- emit nothing rather than mislabel it
        xpry = forward[0]
        d = futs[(sym, xpry)]
        lo = sym.lower()
        add("nifty_futures_basis", f"{lo}_near_month_basis",
            round(d["close"] - d["cash"], 2), "index_points", NEAR_MONTH_SRC)
        add("nifty_futures_basis", f"{lo}_near_month_expiry",
            float(xpry.replace("-", "")), "yyyymmdd", NEAR_MONTH_SRC)
        add("nifty_futures_basis", f"{lo}_near_month_days_to_expiry",
            float((_d(xpry) - _d(trad_dt)).days), "days", NEAR_MONTH_SRC)

    nifty_cash = next((d["cash"] for (s, _), d in futs.items() if s == "NIFTY"), None)
    if nifty_cash:
        add("nifty_price_structure", "nifty_cash_close", nifty_cash, "index_points")

    # --- option chain, nearest FORWARD expiry. On an expiry day the chain
    # expiring that session is settling, not positioning, so min(opts) would
    # read the wrong contract -- take the nearest expiry strictly after TradDt
    # and fall back to the same-day one only if that is all there is.
    for sym in ("NIFTY", "BANKNIFTY"):
        chains = {x: v for (sy, x), v in opts.items() if sy == sym}
        if not chains:
            continue
        # NIFTY keeps its legacy unprefixed metric names; BANKNIFTY is prefixed.
        p = "" if sym == "NIFTY" else "banknifty_"
        forward = [x for x in chains if x > trad_dt]
        xpry = min(forward) if forward else min(chains)
        ce, pe = chains[xpry]["ce"], chains[xpry]["pe"]
        tot_ce, tot_pe = sum(ce.values()), sum(pe.values())
        if tot_ce:
            add("option_chain_positioning", p + "pcr_oi", round(tot_pe / tot_ce, 3), "ratio")
        if ce:
            add("option_chain_positioning", p + "max_ce_oi_strike", max(ce, key=ce.get), "index_points")
            add("option_chain_positioning", p + "max_ce_oi", ce[max(ce, key=ce.get)], "contracts")
        if pe:
            add("option_chain_positioning", p + "max_pe_oi_strike", max(pe, key=pe.get), "index_points")
            add("option_chain_positioning", p + "max_pe_oi", pe[max(pe, key=pe.get)], "contracts")
        # max pain: strike where total writer payout is smallest
        strikes = sorted(set(ce) | set(pe))
        if strikes:
            pain = {
                s: sum(ce.get(k, 0) * max(s - k, 0) for k in strikes)
                   + sum(pe.get(k, 0) * max(k - s, 0) for k in strikes)
                for s in strikes
            }
            add("option_chain_positioning", p + "max_pain_strike", min(pain, key=pain.get),
                "index_points")
        add("option_chain_positioning", p + "chain_expiry", float(xpry.replace("-", "")),
            "yyyymmdd")
        # near-the-money walls: top 5 strikes by OI within +-5% of cash, per side,
        # with the session's OI change. Rank-keyed (not strike-keyed) so each metric
        # name is a series across sessions; the strike itself is a metric too.
        cash = next((d["cash"] for (s_, _), d in futs.items() if s_ == sym), None)
        if cash:
            for leg, book in (("ce", ce), ("pe", pe)):
                near = {k: v for k, v in book.items() if abs(k / cash - 1) <= 0.05}
                for n, k in enumerate(sorted(near, key=near.get, reverse=True)[:5], 1):
                    add("option_chain_positioning", f"{p}{leg}_wall{n}_strike", k, "index_points")
                    add("option_chain_positioning", f"{p}{leg}_wall{n}_oi", near[k], "contracts")
                    add("option_chain_positioning", f"{p}{leg}_wall{n}_oi_chg",
                        chains[xpry][leg + "_chg"].get(k, 0), "contracts")
    return upsert(con, rows)


def load_participant_oi(con, graph_file: str = INDIA_OPEN,
                        node_id: str = "fii_derivative_positioning") -> int:
    """fii_derivative_positioning, from the participant_oi archive in
    fii_dii.db. Net short is fut_idx_short - fut_idx_long, the figure the
    graph's watch_next quotes as a negative number."""
    if not FII_DII_DB.exists():
        return 0
    src = "nse_participant_oi:fii_dii.db/participant_oi"
    rows = []
    with sqlite3.connect(FII_DII_DB) as fd:
        fd.row_factory = sqlite3.Row
        for r in fd.execute(
                "SELECT date_iso, fut_idx_long, fut_idx_short, total_long, total_short"
                " FROM participant_oi WHERE client_type LIKE 'FII%' ORDER BY date_iso"):
            net = (r["fut_idx_long"] or 0) - (r["fut_idx_short"] or 0)
            for metric, value in (("index_futures_net", net),
                                  ("index_futures_long", r["fut_idx_long"]),
                                  ("index_futures_short", r["fut_idx_short"])):
                if value is None:
                    continue
                rows.append({"graph_file": graph_file,
                             "node_id": node_id,
                             "metric": metric, "as_of": r["date_iso"],
                             "value": float(value), "unit": "contracts", "source": src})
    return upsert(con, rows)


def load_fii_dii_cash(con, graph_file: str = INDIA_OPEN,
                      node_id: str = "fii_dii_cash_flow_today",
                      node_by_side: dict | None = None) -> int:
    """fii_dii_cash_flow_today, from fii_dii_daily in fii_dii.db (Rs crore).
    `node_by_side` ({'fii': node, 'dii': node}) splits the two cohorts onto
    separate nodes for a graph that models them separately (fii-flows)."""
    if not FII_DII_DB.exists():
        return 0
    rows = []
    with sqlite3.connect(FII_DII_DB) as fd:
        fd.row_factory = sqlite3.Row
        for r in fd.execute("SELECT * FROM fii_dii_daily ORDER BY date_iso"):
            src = f"nse_fiidii:{r['source'] or 'fii_dii_daily'}"
            for metric in ("fii_buy", "fii_sell", "fii_net",
                           "dii_buy", "dii_sell", "dii_net"):
                if r[metric] is None:
                    continue
                rows.append({"graph_file": graph_file,
                             "node_id": (node_by_side or {}).get(metric[:3], node_id),
                             "metric": metric, "as_of": r["date_iso"],
                             "value": float(r[metric]), "unit": "Rs_crore",
                             "source": src})
    return upsert(con, rows)


KRX_FLOW_SOURCE = "naver_krx:fii_dii.db/krx_investor_flow"


def load_krx_flows(con, graph_file: str = KOSPI_OPEN,
                   node_id: str = "foreign_net_flow_korea") -> int:
    """foreign_net_flow_korea, from krx_investor_flow in fii_dii.db (filled by
    stock_tracker.utils.krx / `mac kospi flows`). Net buys in 100m KRW
    (10,000 = 1 trn KRW): foreign/inst/retail_net for KOSPI cash, fut_* for
    KOSPI 200 futures. foreign_streak is the signed run of same-sign foreign
    cash sessions ending that day (-4 = fourth straight net-sell session), the
    'streak' the node's definition reads."""
    if not FII_DII_DB.exists():
        return 0
    with sqlite3.connect(FII_DII_DB) as fd:
        if not fd.execute("SELECT 1 FROM sqlite_master WHERE name='krx_investor_flow'").fetchone():
            return 0
        flow = fd.execute("SELECT date_iso, market, foreign_net, inst_net, retail_net"
                          " FROM krx_investor_flow ORDER BY date_iso").fetchall()
    rows, streak = [], 0

    def add(metric, as_of, value, unit="krw_100m"):
        rows.append({"graph_file": graph_file, "node_id": node_id, "metric": metric,
                     "as_of": as_of, "value": float(value), "unit": unit,
                     "source": KRX_FLOW_SOURCE, "confidence": "primary"})
    for d, market, *vals in flow:
        prefix = "fut_" if market == "FUT" else ""
        for name, v in zip(("foreign_net", "inst_net", "retail_net"), vals):
            if v is not None:
                add(prefix + name, d, v)
        if market == "KOSPI" and vals[0]:
            sign = 1 if vals[0] > 0 else -1
            streak = streak + sign if streak * sign > 0 else sign
            add("foreign_streak", d, streak, "sessions")
    return upsert(con, rows)


# yfinance ticker -> (graph node it keys off, metric[, unit="usd"[, volume=True]]).
# Prices are the quoted signal; the node says what the price is evidence *for*.
AI_CAPEX_TICKERS = {
    "MU": ("hbm_supply", "mu_close"),
    "NVDA": ("nvidia_datacenter_revenue", "nvda_close"),
    "AMD": ("ai_accelerator_supply", "amd_close"),
    "AVGO": ("custom_silicon_share", "avgo_close"),
    "ORCL": ("counterparty_creditworthiness", "orcl_close"),
    "CRWV": ("neocloud_capex", "crwv_close"),
    "^SOX": ("ai_investor_sentiment", "sox_close"),
}
# No FRED table: the Treasury yields and HY OAS this graph reads are us-macro
# plugs, loaded under US_MACRO (see PLUG_NODES). HY OAS used to load here as
# ai_infra_debt_issuance/hy_oas, which left the us-macro corporate_credit_spreads
# copy stale beside its own ig_oas.

# us-macro owns the plug nodes. Index/FX/commodity levels carry no volume.
US_MACRO_TICKERS = {
    "DX-Y.NYB": ("us_dollar_index", "dxy_close", "index", False),
    "BZ=F": ("crude_oil_price", "brent_close", "usd", False),
    "GC=F": ("gold_price", "gold_close", "usd", False),
}
US_MACRO_FRED = {
    "DFF": ("fed_funds_rate", "effr", "pct"),
    "DGS2": ("us_treasury_yields", "y2", "pct"),
    "DGS10": ("us_treasury_yields", "y10", "pct"),
    "DGS30": ("us_treasury_yields", "y30", "pct"),
    # the 10y real yield is the decomposition leg of us_term_premium (nominal =
    # real + breakeven, and separately = expected path + term premium), so it
    # belongs beside it under the owner graph. fed-hike defines the node too and
    # queries this copy -- it used to load its own, which split the decomposition
    # across two graph_files and made a us-macro series() lookup come back empty.
    "DFII10": ("us_real_interest_rate", "real10", "pct"),
    # sourced 2026-10-07 after four passes listing them as "not sourced"
    "BAMLC0A0CM": ("corporate_credit_spreads", "ig_oas", "pct"),
    "BAMLH0A0HYM2": ("corporate_credit_spreads", "hy_oas", "pct"),
    "DEXJPUS": ("usd_jpy", "usdjpy", "jpy"),
    "DCOILWTICO": ("crude_oil_price", "wti_close", "usd"),   # EIA spot, lags ~a week
    "PCEPILFE": ("us_inflation", "core_pce_index", "index"),  # BEA, monthly; yoy is derived
}
# yfinance index yields cover a FRED outage for the 10y/30y only; stored under
# their own source so they never mix with FRED rows (FRED stays authoritative).
US_MACRO_FRED_FALLBACK = {"DGS10": "^TNX", "DGS30": "^TYX"}
# NY Fed's ACM 10y term premium -- not on FRED, published as one ~10MB workbook
ACM_URL = "https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls"
ACM_SOURCE = "nyfed:ACMTP10"

# us-open: settled closes only. Europe and the futures are still trading when the
# US premarket is read, so today's bar is a snapshot, not a close -- those tickers
# are `live` and never store today. A premarket level goes through record() with a
# timestamped source instead.
US_OPEN_TICKERS = {
    "^N225": ("asian_equity_close", "nikkei_close", "index", False),
    "^HSI": ("asian_equity_close", "hsi_close", "index", False),
    "^KS11": ("asian_equity_close", "kospi_close", "index", False),
    "^STOXX50E": ("european_equity_session", "eurostoxx50_close", "index", False),
    "^GDAXI": ("european_equity_session", "dax_close", "index", False),
    "^FTSE": ("european_equity_session", "ftse_close", "index", False),
    "ES=F": ("us_equity_futures", "es_close", "index", False),
    "NQ=F": ("us_equity_futures", "nq_close", "index", False),
}
US_OPEN_LIVE = frozenset({"^STOXX50E", "^GDAXI", "^FTSE", "ES=F", "NQ=F"})

# fed-hike: nodes native to this graph. Plug nodes it also reads (funds rate,
# yields, dollar, crude, and us_real_interest_rate -- which this graph also
# defines natively, but us-macro owns) come from US_MACRO: query them with
# `series <node> --graph-file ontology/us-macro-domain.json`.
FED_HIKE_FRED = {
    "T10YIE": ("inflation_expectations", "breakeven10", "pct"),
    "T5YIE": ("inflation_expectations", "breakeven5", "pct"),
    "MORTGAGE30US": ("us_mortgage_rate", "pmms30", "pct"),
    "GDPNOW": ("gdp_nowcast", "gdpnow", "pct"),
}
# FRED keeps one row per quarter for GDPNow, dated the quarter's first day, and
# rewrites its value at every update. Resuming the day after it would freeze the
# quarter's first estimate, so these resume ON the newest stored date.
FRED_REVISED_IN_PLACE = frozenset({"GDPNOW"})
# BEA revises core PCE months back, and yoy is derived by dividing two stored
# rows, so every stored month must be of one vintage: these re-read from the
# EARLIEST stored date.
FRED_REVISED_HISTORY = frozenset({"PCEPILFE"})

FII_FLOWS_TICKERS = {
    "^INDIAVIX": ("india_vix", "india_vix_close", "index", False),
}
FII_FLOWS_NODES = {"fii": "fii_equity_flows", "dii": "domestic_dii_flows"}


def _fred_csv(series_id: str, start: str, retries: int = 1) -> list[tuple[str, float]]:
    """One FRED series as [(date, value)]; FRED sometimes serves the CSV zipped."""
    from stock_tracker.utils.fetch import http_get
    import io
    # No cosd=: since 2026-12-19 FRED's edge answers 403 to a start date, from
    # curl and Python alike, and 200 to the bare id. The full history comes back
    # and `start` is applied below.
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    last = None
    for i in range(retries):
        try:
            # No browser User-Agent: FRED stalls "Mozilla/5.0" until the read
            # times out, but answers a library default UA. 10-12s is normal
            # (2026-12-19), so the timeout leaves room above that.
            raw = http_get(url, timeout=30)
            if raw[:2] == b"PK":
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    name = next(n for n in z.namelist() if n.startswith("daily") and n.endswith(".csv")
                                and "close" not in n)
                    raw = z.read(name)
            out = []
            for r in csv.reader(raw.decode().splitlines()[1:]):
                if len(r) >= 2 and r[0] >= start and r[1] not in ("", "."):
                    out.append((r[0], float(r[1])))
            return out
        except Exception as e:  # noqa: BLE001 - network flake, retried
            last = e
    raise RuntimeError(f"FRED {series_id} failed: {last}")


FRED_PAGE = "https://fred.stlouisfed.org/series/DGS10"


def fred_safari_js(starts: dict[str, str]) -> str:
    """JS for the local-mac `safari__js` tool, run on a FRED page (same origin):
    fetches each {series_id: start} CSV and leaves {id: [[date, value], ...]} as
    JSON in window.__fred. The fetch is async -- poll `window.__fred||'pending'`,
    write the result to a file, then `ingest-fred <file>`. For when Python can't
    reach FRED but Safari can."""
    return ("(async()=>{const o={};for(const [id,st] of Object.entries(" + json.dumps(starts)
            + ")){const t=await (await fetch('/graph/fredgraph.csv?id='+id)).text();"
            "o[id]=t.trim().split('\\n').slice(1).map(l=>l.split(','))"
            ".filter(r=>r[0]>=st&&r[1]&&r[1]!='.')}window.__fred=JSON.stringify(o)})(); 'started'")


def ingest_fred(con, data: dict[str, list]) -> int:
    """Store a Safari-fetched {series_id: [[date, value], ...]} exactly as
    load_market would (source fred:<id>, primary), routed to the graph whose
    FRED table owns the series."""
    rows = []
    for sid, pts in data.items():
        if sid not in FRED_OWNER:
            raise ValueError(f"{sid!r} is not in any loader's FRED table")
        graph_file, (node, metric, unit) = FRED_OWNER[sid]
        rows += [{"graph_file": graph_file, "node_id": node, "metric": metric, "as_of": d,
                  "value": float(v), "unit": unit, "source": f"fred:{sid}",
                  "confidence": "primary"} for d, v in pts]
    return upsert(con, rows) if rows else 0


def latest_as_of(con, graph_file: str, node_id: str, metric: str,
                 source: str | None = None) -> str | None:
    """Most recent stored as_of for one metric -- the 'already fetched?' check.
    `source` narrows it, so a fallback row can't mark the primary feed current."""
    q = "SELECT MAX(as_of) a FROM node_metrics WHERE node_id=? AND metric=?"
    args = [node_id, canonical_metric(node_id, metric)]
    if source:
        q, args = q + " AND source=?", args + [source]
    r = con.execute(q, args).fetchone()
    return r["a"] if r else None


def earliest_as_of(con, node_id: str, metric: str, source: str) -> str | None:
    """Oldest stored as_of for one metric from one source."""
    r = con.execute("SELECT MIN(as_of) a FROM node_metrics WHERE node_id=? AND metric=? AND source=?",
                    (node_id, canonical_metric(node_id, metric), source)).fetchone()
    return r["a"] if r else None


def _yf_fetch(tickers: list[str], since: str) -> dict[str, list[tuple]]:
    """{ticker: [(date, close, volume | None)]} from yfinance."""
    import pandas as pd
    import yfinance as yf
    from stock_tracker.utils.settled_close import fill_latest_close
    df = yf.download(tickers, start=since, progress=False, auto_adjust=False)
    out: dict[str, list[tuple]] = {}
    for t in tickers:
        if t not in df["Close"].columns:
            continue
        vol = df["Volume"][t]
        # High is set on a bar whose close is blank; a day this market was shut has neither
        bars = pd.DataFrame({c: df[c][t] for c in ("High", "Close", "Adj Close")}).dropna(subset=["High"])
        rows = []
        for ts, v in fill_latest_close(bars, t)["Adj Close"].dropna().items():
            vv = vol.get(ts)
            rows.append((ts.date().isoformat(), float(v),
                         float(vv) if vv is not None and vv == vv and vv else None))
        out[t] = rows
    return out


_FOREIGN_INDEX = ("^N225", "^HSI", "^KS11", "^TWII", "^AXJO", "^GDAXI", "^FTSE",
                  "^FCHI", "^STOXX", "^SSEC", "000001.SS")
_FOREIGN_SUFFIX = (".KS", ".KQ", ".T", ".HK", ".TW", ".SS", ".SZ", ".L", ".DE", ".PA", ".AX")


def _ticker_exchange(ticker: str) -> str | None:
    """Session clock a yfinance ticker settles on: NSE for Indian listings and
    indices, None for other non-US markets (no clock here -- callers name those
    in `live`), NYSE (16:00 ET) for the rest: US stocks/indices, US-hours
    futures (BZ=F, GC=F, DX-Y.NYB) and the ^TNX/^TYX yields."""
    t = ticker.upper()
    if t.endswith((".NS", ".BO")) or t.startswith(("^NSE", "^BSE", "^INDIA")):
        return "NSE"
    if t.startswith(_FOREIGN_INDEX) or t.endswith(_FOREIGN_SUFFIX):
        return None
    return "NYSE"


def _wall_date(now=None) -> date:
    """The calendar date at `now` -- `date.today()` when no clock is injected.

    `now` is the one clock a loader reads: this is the wall-clock half of it
    (an upper bound on any storable bar date, and the cold-store resume
    anchor), `_settled_through` the session half. An aware `now` is read in
    local time, so the two halves can't disagree about what day it is -- the
    reason a test can pin `now` and get a fully determined window.
    """
    if now is None:
        return date.today()
    return (now.astimezone() if now.tzinfo else now).date()


def _settled_through(ticker: str, now=None) -> str:
    """Newest bar date that is a settled close for `ticker` at `now`. Bars
    after it are an in-progress session's live quote, and are never stored."""
    from datetime import timedelta
    from stock_tracker.utils.trading_date import effective_trading_datetime, market_close
    ex = _ticker_exchange(ticker)
    if ex is None:
        return "9999-12-31"
    eff = effective_trading_datetime(now, exchange=ex)
    d = eff.date()
    return (d if eff.time() >= market_close(ex) else d - timedelta(days=1)).isoformat()


def load_market(con, graph_file: str, tickers: dict | None = None, fred: dict | None = None,
                fred_fallback: dict | None = None, start: str | None = None,
                live=frozenset(), fetch_yf=_yf_fetch, fetch_fred=None, now=None) -> dict:
    """Closes (yfinance) and rate series (FRED) for one graph file, table-driven.

    Incremental: with no `start`, each metric resumes from the day after its
    newest stored as_of (60 days back on a cold store), so a re-run fetches
    only what is missing. A FRED_REVISED_IN_PLACE series resumes on that date
    instead, so its current row is overwritten with the revised value, and a
    FRED_REVISED_HISTORY series re-reads from its earliest stored as_of.
    Closes are source `yfinance`, FRED rows `fred:<id>` -- FRED lags the close
    by a day, so a missing latest FRED date is expected, not an error. `live` tickers are still trading when the loader
    runs, so today's bar is dropped rather than stored as a close. A failed
    leg, or a ticker yfinance returned nothing for, is reported, never
    silently dropped. A bar dated after the ticker's last settled session
    (an open session's live quote) is never stored, whatever the caller --
    see `_settled_through`. `fetch_yf` / `fetch_fred` / `now` are injectable
    for tests; `now` is the loader's only clock -- both the wall date and the
    settled-session bound come from it, so a pinned `now` fully determines
    the fetch window.
    """
    from datetime import timedelta
    fetch_fred = fetch_fred or _fred_csv
    today = _wall_date(now)
    tickers, fred, fred_fallback = tickers or {}, fred or {}, fred_fallback or {}

    def resume(node, metric, source=None, sid=None):
        if start:
            return start
        last = latest_as_of(con, graph_file, node, metric, source)
        if last and sid in FRED_REVISED_HISTORY:
            return earliest_as_of(con, node, metric, source)
        if last and sid in FRED_REVISED_IN_PLACE:
            return last
        return (_d(last) + timedelta(days=1)).isoformat() if last else (today - timedelta(days=60)).isoformat()

    report = {"rows": 0, "failed": [], "safari": {}}
    rows: list[dict] = []

    spec = {t: (s[0], s[1], s[2] if len(s) > 2 else "usd", s[3] if len(s) > 3 else True)
            for t, s in tickers.items()}
    # a metric already current has a floor past the newest bar it could store;
    # asking yfinance for an empty window is an error, not a 0-row success -- it
    # answers "possibly delisted; no price data found", which reads like a broken
    # feed. The window ends at the ticker's last SETTLED session, not today: a
    # ticker current through yesterday's close resumes at today, and during
    # today's open session (or before it) there is nothing settled left to fetch.
    floors = {t: resume(node, metric) for t, (node, metric, _, _) in spec.items()}
    spec = {t: v for t, v in spec.items()
            if floors[t] <= min(today.isoformat(), _settled_through(t, now))}
    if spec:
        try:
            data = fetch_yf(list(spec), min(floors[t] for t in spec))
            for t, (node, metric, unit, with_vol) in spec.items():
                if t not in data:
                    report["failed"].append(f"yfinance {t}: no data returned")
                    continue
                settled = _settled_through(t, now)
                for d, v, vv in data[t]:
                    if d < floors[t] or d > settled or (t in live and d >= today.isoformat()):
                        continue
                    rows.append({"graph_file": graph_file, "node_id": node, "metric": metric,
                                 "as_of": d, "value": round(v, 2), "unit": unit,
                                 "source": "yfinance", "confidence": "secondary"})
                    # volume rides along so a 'close on >1.5x vol' test is a query
                    if with_vol and vv:
                        rows.append({"graph_file": graph_file, "node_id": node,
                                     "metric": metric.replace("_close", "_volume"),
                                     "as_of": d, "value": vv, "unit": "shares",
                                     "source": "yfinance", "confidence": "secondary"})
        except Exception as e:  # noqa: BLE001
            report["failed"].append(f"yfinance: {e}")

    if fred:
        from concurrent.futures import ThreadPoolExecutor

        # resume() reads the sqlite connection, which is bound to this thread --
        # resolve every start date here, before the workers run
        starts = {sid: resume(node, metric, f"fred:{sid}", sid)
                  for sid, (node, metric, _) in fred.items()}

        def fetch(item):
            sid, _ = item
            try:
                return item, fetch_fred(sid, starts[sid]), None
            except Exception as e:  # noqa: BLE001
                return item, [], str(e)

        with ThreadPoolExecutor(max_workers=len(fred)) as ex:
            results = list(ex.map(fetch, fred.items()))
        for (sid, (node, metric, unit)), data, err in results:
            for d, v in data:
                rows.append({"graph_file": graph_file, "node_id": node, "metric": metric,
                             "as_of": d, "value": v, "unit": unit,
                             "source": f"fred:{sid}", "confidence": "primary"})
            if err:
                report["failed"].append(err)
                report["safari"][sid] = starts[sid]
                # same empty-window guard as the closes above: bound the resume
                # against the fallback ticker's last settled session, not today
                tk = fred_fallback.get(sid)
                settled = _settled_through(tk, now) if tk else None
                if tk and starts[sid] <= min(today.isoformat(), settled):
                    try:
                        for d, v, _ in fetch_yf([tk], starts[sid]).get(tk, []):
                            if starts[sid] <= d <= settled:
                                rows.append({"graph_file": graph_file, "node_id": node,
                                             "metric": metric, "as_of": d, "value": round(v, 3),
                                             "unit": unit, "source": f"yfinance:{tk}",
                                             "confidence": "secondary"})
                    except Exception as e2:  # noqa: BLE001
                        report["failed"].append(f"yfinance {tk}: {e2}")

    report["rows"] = upsert(con, rows) if rows else 0
    return report


def load_ai_capex_market(con, start: str | None = None, graph_file: str = AI_CAPEX, **kw) -> dict:
    """ai-capex closes. The Treasury yields and HY OAS it reads are us-macro plugs."""
    return load_market(con, graph_file, AI_CAPEX_TICKERS, start=start, **kw)


def _acm_fetch(start: str) -> list[tuple[str, float]]:
    """[(date, ACMTP10 pct)] from the NY Fed workbook's daily sheet, on/after start."""
    from stock_tracker.utils.fetch import http_get
    import io

    import pandas as pd
    raw = http_get(ACM_URL, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    df = pd.read_excel(io.BytesIO(raw), sheet_name="ACM Daily", usecols=["DATE", "ACMTP10"])
    out = []
    for d, v in zip(df["DATE"], df["ACMTP10"]):
        iso = datetime.strptime(str(d), "%d-%b-%Y").date().isoformat()
        if iso >= start and v == v:
            out.append((iso, round(float(v), 3)))
    return out


def load_us_macro(con, start: str | None = None, fetch_acm=None, now=None, **kw) -> dict:
    """The shared plug nodes, once, under their owner graph, plus the ACM term
    premium (incremental like the rest; a download failure is reported)."""
    from datetime import timedelta
    rep = load_market(con, US_MACRO, US_MACRO_TICKERS, US_MACRO_FRED,
                      US_MACRO_FRED_FALLBACK, start, now=now, **kw)
    fetch_acm = fetch_acm or _acm_fetch
    last = latest_as_of(con, US_MACRO, "us_term_premium", "acm_tp10")
    since = start or ((_d(last) + timedelta(days=1)).isoformat() if last
                      else (_wall_date(now) - timedelta(days=60)).isoformat())
    try:
        rows = [{"graph_file": US_MACRO, "node_id": "us_term_premium", "metric": "acm_tp10",
                 "as_of": d, "value": v, "unit": "pct", "source": ACM_SOURCE,
                 "confidence": "primary"} for d, v in fetch_acm(since)]
        rep["rows"] += upsert(con, rows) if rows else 0
    except Exception as e:  # noqa: BLE001
        rep["failed"].append(f"ACM term premium: {e}")
    return rep


def load_us_open(con, start: str | None = None, **kw) -> dict:
    """Settled Asia/Europe/futures closes for the us-open graph."""
    return load_market(con, US_OPEN, US_OPEN_TICKERS, start=start, live=US_OPEN_LIVE, **kw)


def load_fed(con, start: str | None = None, **kw) -> dict:
    """Fed-hike graph's own FRED series (real rate, breakevens, PMMS, GDPNow)."""
    return load_market(con, FED_HIKE, fred=FED_HIKE_FRED, start=start, **kw)


def load_fii_flows(con, start: str | None = None, **kw) -> dict:
    """fii-flows graph: fii_dii.db remapped onto this graph's own node ids
    (cash split into fii_equity_flows / domestic_dii_flows, participant OI onto
    fii_index_futures_positioning), plus India VIX."""
    rep = load_market(con, FII_FLOWS, FII_FLOWS_TICKERS, start=start, **kw)
    rep["rows"] += load_participant_oi(con, FII_FLOWS, "fii_index_futures_positioning")
    rep["rows"] += load_fii_dii_cash(con, FII_FLOWS, node_by_side=FII_FLOWS_NODES)
    return rep


KALSHI_API = "https://api.elections.kalshi.com/trade-api/v2/markets?event_ticker={event}"
KALSHI_EVENT = "KXFEDDECISION-26DEC"
# market-ticker suffix -> outcome word in the metric name. hike/hold match the
# metrics past runs recorded by hand (dec09_hike_prob_kalshi, dec09_hold_prob_kalshi).
KALSHI_OUTCOMES = {"H25": "hike", "H26": "hike_gt25", "H0": "hold",
                   "C25": "cut", "C26": "cut_gt25"}


def _kalshi_fetch(event: str) -> list[dict]:
    from stock_tracker.utils.fetch import http_get
    return json.loads(http_get(KALSHI_API.format(event=event), timeout=20))["markets"]


def load_kalshi(con, event: str = KALSHI_EVENT, fetch=_kalshi_fetch, now=None) -> dict:
    """One FOMC decision event's Kalshi odds, one row per outcome, under the
    fed-hike graph's market_policy_path node.

    metric = <meeting>_<outcome>_prob_kalshi (e.g. dec09_hike_prob_kalshi),
    value = last trade x 100 in pct, value_text = bid/ask/previous and Kalshi's
    updated_time, as_of = the capture date. Odds move intraday: a re-run the same
    day replaces that day's row, so the store keeps the last capture per day.
    The meeting tag comes from the market's close_time, so the next meeting's
    event ticker needs no code change.
    """
    report = {"rows": 0, "failed": [], "latest": {}}
    try:
        markets = fetch(event)
    except Exception as e:  # noqa: BLE001
        report["failed"].append(f"kalshi {event}: {e}")
        return report
    as_of = _wall_date(now).isoformat()
    rows = []
    for m in markets:
        suffix = m["ticker"].rsplit("-", 1)[-1]
        outcome = KALSHI_OUTCOMES.get(suffix, suffix.lower())
        last = m.get("last_price_dollars")
        if last in (None, ""):
            report["failed"].append(f"kalshi {m['ticker']}: no last price")
            continue
        meeting = datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).strftime("%b%d").lower()
        metric = f"{meeting}_{outcome}_prob_kalshi"
        pct = round(float(last) * 100, 1)
        rows.append({"graph_file": FED_HIKE, "node_id": "market_policy_path", "metric": metric,
                     "as_of": as_of, "value": pct,
                     "value_text": (f"bid {m.get('yes_bid_dollars')} / ask {m.get('yes_ask_dollars')}"
                                    f" / prev {m.get('previous_price_dollars')}"
                                    f" @ {m.get('updated_time')}"),
                     "unit": "pct", "source": f"kalshi_api:{m['ticker']}", "confidence": "primary"})
        report["latest"][metric] = pct
    report["rows"] = upsert(con, rows) if rows else 0
    return report


TREASURY_PAR_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                    "daily-treasury-rate-archives/par-yield-curve-rates-{year}.csv")
TREASURY_PAR_SRC = "treasury_par_csv"
# CSV column -> metric under us_treasury_yields (the names past runs recorded by hand)
TREASURY_PAR_COLS = {"1 Mo": "par_1m", "3 Mo": "par_3m", "6 Mo": "par_6m", "1 Yr": "par_1y",
                     "2 Yr": "par_2y", "3 Yr": "par_3y", "5 Yr": "par_5y", "7 Yr": "par_7y",
                     "10 Yr": "par_10y", "20 Yr": "par_20y", "30 Yr": "par_30y"}


def _treasury_par_fetch(year: int) -> str:
    """One calendar year of the daily par curve as CSV text.

    A static file per year; the old daily-treasury-rates.csv query URL has
    returned 404 since Treasury's TextView redesign (seen 2026-12).
    """
    from stock_tracker.utils.fetch import http_get
    return http_get(TREASURY_PAR_URL.format(year=year), timeout=60).decode()


def load_treasury_par(con, start: str | None = None, fetch=_treasury_par_fetch, now=None) -> dict:
    """Treasury's daily par yield curve onto us-macro's us_treasury_yields plug.

    Published the evening of the session, a day before FRED's DGS* copy of the
    same curve. Incremental on par_10y (60 days back on a cold store); the CSV
    is served per calendar year, so a window spanning New Year fetches both.
    """
    today = _wall_date(now)
    if not start:
        last = latest_as_of(con, US_MACRO, "us_treasury_yields", "par_10y", TREASURY_PAR_SRC)
        start = ((_d(last) + timedelta(days=1)).isoformat() if last
                 else (today - timedelta(days=60)).isoformat())
    report = {"rows": 0, "failed": [], "latest": {}}
    if start > today.isoformat():
        return report
    rows = []
    for year in range(_d(start).year, today.year + 1):
        try:
            text = fetch(year)
        except Exception as e:  # noqa: BLE001
            report["failed"].append(f"treasury par {year}: {e}")
            continue
        for r in csv.DictReader(text.splitlines()):
            iso = datetime.strptime(r["Date"], "%m/%d/%Y").date().isoformat()
            if iso < start:
                continue
            for col, metric in TREASURY_PAR_COLS.items():
                v = (r.get(col) or "").strip()
                if v in ("", "N/A"):
                    continue
                rows.append({"graph_file": US_MACRO, "node_id": "us_treasury_yields",
                             "metric": metric, "as_of": iso, "value": float(v), "unit": "pct",
                             "source": TREASURY_PAR_SRC, "confidence": "primary"})
                if iso >= report["latest"].get(metric, ("",))[0]:
                    report["latest"][metric] = (iso, float(v))
    report["rows"] = upsert(con, rows) if rows else 0
    return report


COT_LATEST_URL = "https://www.cftc.gov/dea/futures/deacmxlf.htm"
COT_DATED_URL = ("https://www.cftc.gov/sites/default/files/files/dea/cotarchives/"
                 "{year}/futures/deacmxlf{mmddyy}.htm")
COT_SRC = "cftc_cot_futures_only"
# First as-of date of the twice-weekly report: Monday data out Wednesday, Wednesday
# data out Friday. Reports before it carry Tuesday data, one a week.
COT_SEMIWEEKLY_FROM = "2026-12-14"
COT_GOLD_HEADER = "GOLD - COMMODITY EXCHANGE INC."  # not MICRO GOLD, a different contract
COT_NODE = "comex_futures_positioning"
COT_GRAPH = "ontology/gold-price-domain.json"


def _cot_fetch(as_of: str | None = None) -> str:
    """The CFTC futures-only COMEX report: newest posted, or the dated archive file
    for one as-of date (see COT_SEMIWEEKLY_FROM for which weekdays exist). Released
    15:30 ET two days after the as-of date (three before the switch), later around
    holidays."""
    from stock_tracker.utils.fetch import http_get
    if as_of:
        d = _d(as_of)
        url = COT_DATED_URL.format(year=d.year, mmddyy=d.strftime("%m%d%y"))
    else:
        url = COT_LATEST_URL
    # cftc.gov answered 403 to urllib's default agent; keep naming one it accepts
    return http_get(url, timeout=60, headers={"User-Agent": "curl/8.7.1"}).decode("latin-1")


def parse_cot_gold(text: str) -> dict:
    """Gold's 'All' row from a CFTC futures-only COMEX report: as_of, open
    interest and the non-commercial long, short and spreading, in contracts."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith(COT_GOLD_HEADER):
            break
    else:
        raise ValueError(f"{COT_GOLD_HEADER!r} block not found")
    block = lines[i:i + 14]
    m = re.search(r"Futures Only, (\w+ \d{1,2}, \d{4})", block[1])
    row = next((ln for ln in block if ln.startswith("All")), None)
    if not (m and row):
        raise ValueError("gold block has no as-of date or 'All' row")
    nums = [int(x.replace(",", "")) for x in re.findall(r"[\d,]+", row.split(":", 1)[1])]
    if len(nums) < 4:
        raise ValueError(f"gold 'All' row too short: {row!r}")
    return {"as_of": datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat(),
            "open_interest": nums[0], "long": nums[1], "short": nums[2], "spreading": nums[3]}


def _cot_as_of_dates(newest: str, weeks: int) -> list[str]:
    """Regular report dates before `newest`, back to `weeks` weeks earlier, newest
    first. A holiday can move a real as-of date; that one then fails to load."""
    out = []
    for k in range(1, 7 * weeks + 1):
        d = _d(newest) - timedelta(days=k)
        if d.weekday() in ((0, 2) if d >= _d(COT_SEMIWEEKLY_FROM) else (1,)):
            out.append(d.isoformat())
    return out


def load_cot(con, weeks: int = 0, fetch=_cot_fetch) -> dict:
    """CFTC COMEX gold positioning onto the comex_futures_positioning node.

    Futures-only non-commercial net = long minus short (it is NOT managed money;
    that needs the disaggregated report). Takes the newest posted report, then
    every report of the `weeks` weeks before it from the dated archive. Re-running is
    harmless: rows are keyed by as-of date.
    """
    report = {"rows": 0, "failed": [], "latest": {}}
    reports = []
    try:
        first = parse_cot_gold(fetch(None))
    except Exception as e:  # noqa: BLE001
        report["failed"].append(f"cot latest: {e}")
        return report
    reports.append(first)
    for d in _cot_as_of_dates(first["as_of"], weeks):
        try:
            got = parse_cot_gold(fetch(d))
            if got["as_of"] != d:
                raise ValueError(f"file is as of {got['as_of']}")
            reports.append(got)
        except Exception as e:  # noqa: BLE001
            report["failed"].append(f"cot {d}: {e}")
    rows = []
    for r in reports:
        net = r["long"] - r["short"]
        vals = {"noncomm_net": (net, "contracts"), "noncomm_long": (r["long"], "contracts"),
                "noncomm_short": (r["short"], "contracts"),
                "open_interest": (r["open_interest"], "contracts"),
                "noncomm_net_pct_oi": (round(100 * net / r["open_interest"], 2), "pct")}
        for metric, (v, unit) in vals.items():
            rows.append({"graph_file": COT_GRAPH, "node_id": COT_NODE, "metric": metric,
                         "as_of": r["as_of"], "value": float(v), "unit": unit,
                         "source": COT_SRC, "confidence": "primary"})
            if r["as_of"] >= report["latest"].get(metric, ("",))[0]:
                report["latest"][metric] = (r["as_of"], float(v))
    report["rows"] = upsert(con, rows) if rows else 0
    return report


# series id -> (graph file, spec), for routing a Safari-fetched FRED pull back
FRED_OWNER = {sid: (gf, spec) for gf, table in ((US_MACRO, US_MACRO_FRED), (FED_HIKE, FED_HIKE_FRED))
              for sid, spec in table.items()}

RISK_REGIME = "ontology/risk-regime-tier-allocation-domain.json"

# NSE ticker -> (AMFI scheme code, metric suffix): the capped overseas ETFs
# whose premium over NAV is the Indian-participation leg of crowding
OVERSEAS_ETFS = {
    "MONQ50.NS": ("149438", "monq50"), "MON100.NS": ("114984", "mon100"),
    "MASPTOP50.NS": ("149169", "masptop50"), "MAFANG.NS": ("148927", "mafang"),
    "MAHKTECH.NS": ("149379", "mahktech"), "HNGSNGBEES.NS": ("140095", "hngsngbees"),
}
PREMIUM_NODE = "international_etf_premium_to_nav"
PREMIUM_SRC = "mfapi.in (AMFI NAV) + NSE close via yfinance"


def _mfapi_nav(code: str) -> dict[str, float]:
    """{iso date: NAV} for one scheme from the mfapi.in mirror of AMFI's history."""
    from stock_tracker.utils.fetch import http_get
    data = json.loads(http_get(f"https://api.mfapi.in/mf/{code}", timeout=30))["data"]
    return {datetime.strptime(x["date"], "%d-%m-%Y").date().isoformat(): float(x["nav"])
            for x in data}


def load_etf_premium(con, start: str | None = None, etfs: dict | None = None,
                     fetch_yf=_yf_fetch, fetch_nav=_mfapi_nav, now=None) -> dict:
    """premium_pct_<etf> = NSE close / AMFI NAV of the same date - 1, in %.

    Only dates with both a NAV and a close are stored, which also drops the
    stale bar yfinance forward-fills on NSE holidays. NAV of date d reflects
    the prior US close, so a day's premium carries a ~1pt timing error; the
    series is for the trend and the peak, not a single day. The NAV histories
    are fetched in parallel threads. Incremental like
    load_market (60 days back on a cold store; pass --start to backfill).
    `now` is the injectable clock, as in load_market.
    """
    from datetime import timedelta
    etfs = etfs or OVERSEAS_ETFS
    today = _wall_date(now)
    floors = {}
    for tk, (_, suffix) in etfs.items():
        last = start or latest_as_of(con, RISK_REGIME, PREMIUM_NODE, f"premium_pct_{suffix}")
        floors[tk] = start or ((_d(last) + timedelta(days=1)).isoformat() if last
                               else (today - timedelta(days=60)).isoformat())
    report = {"rows": 0, "failed": [], "latest": {}}
    todo = [t for t in etfs if floors[t] <= today.isoformat()]
    if not todo:
        return report
    try:
        closes = fetch_yf(todo, min(floors[t] for t in todo))
    except Exception as e:  # noqa: BLE001
        report["failed"].append(f"yfinance: {e}")
        return report

    def nav_or_error(tk):
        try:
            return fetch_nav(etfs[tk][0]), None
        except Exception as e:  # noqa: BLE001
            return None, e

    from concurrent.futures import ThreadPoolExecutor
    have = [t for t in todo if t in closes]
    with ThreadPoolExecutor(max_workers=len(etfs)) as ex:
        navs = dict(zip(have, ex.map(nav_or_error, have)))
    rows = []
    for tk in todo:
        code, suffix = etfs[tk]
        if tk not in closes:
            report["failed"].append(f"yfinance {tk}: no data returned")
            continue
        nav, err = navs[tk]
        if err:
            report["failed"].append(f"mfapi {code} ({tk}): {err}")
            continue
        for d, px, _ in closes[tk]:
            if d < floors[tk] or d not in nav or not nav[d]:
                continue
            prem = round((px / nav[d] - 1) * 100, 1)
            rows.append({"graph_file": RISK_REGIME, "node_id": PREMIUM_NODE,
                         "metric": f"premium_pct_{suffix}", "as_of": d, "value": prem,
                         "unit": "pct", "source": PREMIUM_SRC, "confidence": "secondary"})
            report["latest"][suffix] = (d, prem)
    report["rows"] = upsert(con, rows) if rows else 0
    return report


OVERSEAS_FLOW_NODE = "indian_overseas_fund_demand"


def record_amfi_overseas(con, month: str, fof_net_flow: float, fof_aum: float,
                         etf_net_flow: float, etf_aum: float, source: str) -> int:
    """One month of AMFI's overseas FoF/ETF figures (Rs crore), as_of month end.

    AMFI publishes these only in the monthly note PDF (~10th of the next
    month), whose table layout shifts, so they are read by hand and entered
    here rather than scraped. `source` should cite the note and page."""
    import calendar
    y, m = (int(x) for x in month.split("-"))
    as_of = f"{month}-{calendar.monthrange(y, m)[1]:02d}"
    vals = {"fof_overseas_net_flow": fof_net_flow, "fof_overseas_aum": fof_aum,
            "etf_overseas_net_flow": etf_net_flow, "etf_overseas_aum": etf_aum}
    return upsert(con, [{"graph_file": RISK_REGIME, "node_id": OVERSEAS_FLOW_NODE,
                         "metric": k, "as_of": as_of, "value": v, "unit": "Rs crore",
                         "source": source, "confidence": "primary"} for k, v in vals.items()])


def migrate_plugs(con, src: str = AI_CAPEX) -> int:
    """Re-point any plug-node rows still tagged with `src` at the us-macro owner.
    Rows are node-keyed now, so there is nothing to merge or drop."""
    q = ",".join("?" * len(PLUG_NODES))
    cur = con.execute(f"UPDATE node_metrics SET graph_file = ? WHERE graph_file = ? AND node_id IN ({q})",
                      [US_MACRO, src, *sorted(PLUG_NODES)])
    con.execute(f"UPDATE node_owner SET graph_file = ? WHERE node_id IN ({q})", [US_MACRO, *sorted(PLUG_NODES)])
    con.commit()
    return cur.rowcount


def graph_node_ids(graph_file: str) -> set[str]:
    path = Path(__file__).resolve().parents[2] / graph_file
    return {n["id"] for n in json.loads(path.read_text()).get("nodes", [])}


def graph_path(name: str) -> str:
    """The repo-relative name a graph is stored under, from that name, a bare
    filename or an absolute path. An unknown graph raises: matching no rows
    would read as "nothing stored, 0 stale"."""
    root = Path(__file__).resolve().parents[2]
    for folder in ("", "ontology", "stock_knowledge_graphs"):
        path = (root / folder / name).resolve()
        if path.is_file() and path.is_relative_to(root):
            return path.relative_to(root).as_posix()
    raise ValueError(f"no graph file {name!r} in ontology/ or stock_knowledge_graphs/")


def resolve_graph_file(node_id: str, graph_file: str | None = None) -> str:
    """Where a hand-entered print for `node_id` belongs. A plug node goes to its
    owner copy; the ai-capex graph keeps its own nodes (the historical default);
    anything else must name its graph, so a print never lands under the wrong one."""
    if graph_file:
        return graph_file
    if node_id in PLUG_NODES:
        return US_MACRO
    if node_id in graph_node_ids(AI_CAPEX):
        return AI_CAPEX
    raise ValueError(f"{node_id!r} is neither a shared plug nor an ai-capex node: pass --graph-file")


def set_metric(con, node_id: str, metric: str, as_of: str, value: float, unit: str,
               source: str, confidence: str = "secondary", graph_file: str | None = None,
               new_metric: bool = False) -> int:
    """Hand-entered print (hike odds, a CDS level) -- no feed exists for these,
    so the store only makes them queryable and source-tagged. Never names a
    graph for a known node; `graph_file` only places a node seen for the first time."""
    return upsert(con, [{"graph_file": graph_file, "node_id": node_id, "metric": metric,
                         "as_of": as_of, "value": value, "unit": unit, "source": source,
                         "confidence": confidence}], allow_new=new_metric)


def record(con, graph_file: str | None, node_id: str, metric: str, as_of: str, value: float,
           unit: str, source: str, confidence: str = "secondary") -> int:
    """Back-compat wrapper over set_metric (allows a new metric, as before)."""
    return set_metric(con, node_id, metric, as_of, value, unit, source, confidence,
                      graph_file, new_metric=True)


# ---------------------------------------------------------------- cli

LOADERS = {"load-us-macro": load_us_macro, "load-us-open": load_us_open,
           "load-fed": load_fed, "load-fii-flows": load_fii_flows}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--json", action="store_true",
                    help="print the command's report as one JSON object on one line (for `mac graph_metrics`)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the schema")

    p = sub.add_parser("load-bhavcopy", help="basis + option chain from a UDiFF F&O bhavcopy")
    p.add_argument("paths", nargs="+")

    sub.add_parser("load-flows", help="FII index-futures OI + FII/DII cash from fii_dii.db")

    sub.add_parser("load-krx-flows", help="KRX foreign/inst/retail net flows from fii_dii.db onto kospi-open foreign_net_flow_korea")

    p = sub.add_parser("load-ai-capex", help="closes + yields/HY OAS for the ai-capex graphs (incremental)")
    p.add_argument("--start", help="YYYY-MM-DD; default resumes per metric")

    for name, h in (("load-us-macro", "shared plug nodes (funds rate, yields, dollar, crude, gold, ACM term premium), once, under us-macro"),
                    ("load-us-open", "settled Asia/Europe/futures closes for the us-open graph"),
                    ("load-fed", "fed-hike graph's FRED series (real rate, breakevens, PMMS, GDPNow)"),
                    ("load-fii-flows", "fii-flows graph: fii_dii.db on its own node ids + India VIX")):
        p = sub.add_parser(name, help=h + " (incremental)")
        p.add_argument("--start", help="YYYY-MM-DD; default resumes per metric")

    p = sub.add_parser("load-etf-premium", help="overseas-ETF premium to AMFI NAV for risk-regime (incremental)")
    p.add_argument("--start", help="YYYY-MM-DD; default resumes per ETF")

    p = sub.add_parser("load-kalshi", help="Kalshi FOMC decision odds, one row per outcome, under fed-hike market_policy_path")
    p.add_argument("--event", default=KALSHI_EVENT, help=f"Kalshi event ticker (default {KALSHI_EVENT})")

    p = sub.add_parser("load-treasury-par", help="Treasury daily par yield curve onto us-macro us_treasury_yields (incremental)")
    p.add_argument("--start", help="YYYY-MM-DD; default resumes from the newest par_10y")

    p = sub.add_parser("load-cot", help="CFTC COMEX gold futures-only non-commercial positioning onto comex_futures_positioning")
    p.add_argument("--weeks", type=int, default=0, help="also backfill every report from this many earlier weeks, from the dated archive")

    p = sub.add_parser("record-amfi-overseas", help="one month of AMFI overseas FoF/ETF flow + AUM (Rs crore)")
    p.add_argument("month", help="YYYY-MM")
    for f in ("fof_net_flow", "fof_aum", "etf_net_flow", "etf_aum"):
        p.add_argument(f, type=float)
    p.add_argument("source", help='e.g. "AMFI Monthly Note Sep 2026 p15"')

    p = sub.add_parser("ingest-fred", help="store a Safari-fetched FRED pull (JSON file from fred_safari_js)")
    p.add_argument("path")

    p = sub.add_parser("migrate-plugs", help="move a graph's own copy of the plug nodes onto us-macro")
    p.add_argument("--from", dest="src", default=AI_CAPEX,
                   help="graph file whose plug-node rows to move (default: ai-capex)")

    p = sub.add_parser("record", help="store one hand-entered print (odds, CDS, ...)")
    p.add_argument("node_id")
    p.add_argument("metric")
    p.add_argument("as_of")
    p.add_argument("value", type=float)
    p.add_argument("unit")
    p.add_argument("source")
    p.add_argument("--confidence", default="secondary", choices=CONFIDENCE)
    p.add_argument("--graph-file", help="default: us-macro for a plug node, ai-capex for an ai-capex node, else required")
    p.add_argument("--cadence", choices=CADENCES, help="declare how often this series updates (overrides the rules)")

    p = sub.add_parser("set", help="store one hand-entered print; the owner graph is derived, never passed")
    p.add_argument("node_id")
    p.add_argument("metric")
    p.add_argument("as_of")
    p.add_argument("value", type=float)
    p.add_argument("unit")
    p.add_argument("source")
    p.add_argument("--confidence", default="secondary", choices=CONFIDENCE)
    p.add_argument("--new-metric", action="store_true", help="allow a metric this node has never stored")
    p.add_argument("--graph-file", help="only for a node seen for the first time")
    p.add_argument("--cadence", choices=CADENCES, help="declare how often this series updates (overrides the rules)")

    p = sub.add_parser("set-cadence", help="declare how often a stored series updates, without writing a value")
    p.add_argument("node_id")
    p.add_argument("metric")
    p.add_argument("cadence", choices=CADENCES)

    p = sub.add_parser("get", help="print a node's stored series (alias of series without the graph filter)")
    p.add_argument("node_id")
    p.add_argument("metric", nargs="?")
    p.add_argument("--as-of", help="only this date")
    p.add_argument("--limit", type=int, default=30)

    p = sub.add_parser("series", help="print a node's stored series")
    p.add_argument("node_id")
    p.add_argument("--metric")
    p.add_argument("--graph-file", help="a plug node lives under us-macro; omit to see every graph's rows")
    p.add_argument("--limit", type=int, default=30)

    p = sub.add_parser("latest", help="one session as {node: {metric: value}} JSON")
    p.add_argument("--graph-file", default=INDIA_OPEN)
    p.add_argument("--as-of")

    p = sub.add_parser("freshness", help="newest as_of per node/metric -- run before any fallback fetch")
    p.add_argument("--graph-file")
    p.add_argument("--stale-only", action="store_true", help="only series overdue for their own cadence (undeclared cadence counts as daily)")
    p.add_argument("--node", help="substring filter on node_id or metric")
    p.add_argument("--include-expired", action="store_true", help="also list expired futures contracts")
    p.add_argument("--cadence-report", action="store_true", help="only series whose declared cadence disagrees with their stored dates")

    a = ap.parse_args(argv)
    con = init_db(a.db)
    if not a.json:
        try:
            _print_text(a, run_command(con, a))
        finally:
            refresh_parquet(con)
        return
    # --json: exactly one line, one JSON object, last on stdout. A command that
    # raises still prints one -- {"cmd", "error"} -- and exits 1, so a caller
    # parsing the last line never gets a traceback instead of a result.
    try:
        rep = run_command(con, a)
    except Exception as e:  # noqa: BLE001
        refresh_parquet(con)  # a loader can commit some legs before it raises
        print(json.dumps({"cmd": a.cmd, "error": f"{type(e).__name__}: {e}"}))
        raise SystemExit(1)
    if err := refresh_parquet(con):
        rep["parquet_error"] = err  # `mac graph_metrics` drops stderr on success
    print(json.dumps(_jsonable(rep), default=str))


def _safari_handoff(starts: dict[str, str]) -> dict | None:
    """The FRED hand-off as data: navigate, run `js`, poll, then ingest-fred."""
    if not starts:
        return None
    return {"series": starts, "navigate": FRED_PAGE, "js": fred_safari_js(starts),
            "poll": "window.__fred||'pending'"}


def run_command(con, a) -> dict:
    """Run one parsed subcommand and return its report: always `cmd`, plus
    `rows` (rows written) for every write. Both output modes render this dict,
    so the text and JSON forms cannot disagree."""
    rep: dict = {"cmd": a.cmd}
    if getattr(a, "graph_file", None):
        a.graph_file = graph_path(a.graph_file)
    if a.cmd == "init":
        rep["db"] = a.db
    elif a.cmd == "load-bhavcopy":
        rep["files"] = {Path(pth).name: load_bhavcopy(con, Path(pth)) for pth in a.paths}
        rep["rows"] = sum(rep["files"].values())
    elif a.cmd == "load-flows":
        rep["participant_oi"] = load_participant_oi(con)
        rep["fii_dii_daily"] = load_fii_dii_cash(con)
        rep["rows"] = rep["participant_oi"] + rep["fii_dii_daily"]
    elif a.cmd == "load-krx-flows":
        rep["rows"] = load_krx_flows(con)
        rep["as_of"] = latest_as_of(con, KOSPI_OPEN, "foreign_net_flow_korea", "foreign_net")
        rep["latest"] = (latest(con, KOSPI_OPEN, rep["as_of"])["nodes"]
                         .get("foreign_net_flow_korea", {}) if rep["as_of"] else {})
    elif a.cmd == "load-ai-capex" or a.cmd in LOADERS:
        fn = load_ai_capex_market if a.cmd == "load-ai-capex" else LOADERS[a.cmd]
        r = fn(con, a.start)
        rep.update(rows=r["rows"], failed=r["failed"], safari=_safari_handoff(r.get("safari")))
    elif a.cmd == "load-etf-premium":
        rep.update(load_etf_premium(con, a.start))
    elif a.cmd == "load-kalshi":
        rep.update(load_kalshi(con, a.event), event=a.event)
    elif a.cmd == "load-treasury-par":
        rep.update(load_treasury_par(con, a.start))
    elif a.cmd == "load-cot":
        rep.update(load_cot(con, a.weeks))
    elif a.cmd == "ingest-fred":
        rep["rows"] = ingest_fred(con, json.loads(Path(a.path).read_text()))
    elif a.cmd == "record-amfi-overseas":
        rep["rows"] = record_amfi_overseas(con, a.month, a.fof_net_flow, a.fof_aum,
                                           a.etf_net_flow, a.etf_aum, a.source)
    elif a.cmd == "migrate-plugs":
        rep["rows"] = migrate_plugs(con, a.src)
    elif a.cmd in ("set", "record"):
        rep.update(node_id=a.node_id, metric=canonical_metric(a.node_id, a.metric), as_of=a.as_of,
                   value=a.value,
                   rows=set_metric(con, a.node_id, a.metric, a.as_of, a.value, a.unit, a.source,
                                   a.confidence, a.graph_file, getattr(a, "new_metric", False) or a.cmd == "record"))
        rep["graph_file"] = owner_for(con, a.node_id)
        if getattr(a, "cadence", None):
            set_cadence(con, a.node_id, a.metric, a.cadence)
            rep["cadence"] = a.cadence
    elif a.cmd == "set-cadence":
        set_cadence(con, a.node_id, a.metric, a.cadence)
        rep.update(node_id=a.node_id, metric=canonical_metric(a.node_id, a.metric), cadence=a.cadence, rows=1)
    elif a.cmd == "get":
        pts = [dict(r) for r in series(con, a.node_id, a.metric, None, 10**6)]
        if a.as_of:
            pts = [r for r in pts if r["as_of"] == a.as_of]
        rep.update(node_id=a.node_id, metric=a.metric, points=pts[:a.limit])
    elif a.cmd == "series":
        rep.update(node_id=a.node_id, metric=a.metric, graph_file=a.graph_file,
                   points=[dict(r) for r in series(con, a.node_id, a.metric, a.graph_file, a.limit)],
                   stored_elsewhere=[])
        if not rep["points"]:
            # an empty result for a node that IS stored, just under another
            # graph_file, reads exactly like "no data" -- say where it lives
            # instead. Three us-macro passes searched the web for the ACM/real-yield
            # decomposition that was already in the store under fed-hike.
            rep["stored_elsewhere"] = [dict(r) for r in con.execute(
                "SELECT graph_file, metric, COUNT(*) n, MAX(as_of) latest FROM node_metrics"
                " WHERE node_id = ? GROUP BY graph_file, metric ORDER BY graph_file, metric",
                (a.node_id,))]
    elif a.cmd == "freshness":
        today = date.today()
        rows = freshness(con, a.graph_file, today, a.include_expired)
        if a.cadence_report:
            rows = cadence_disagreements(con, rows)
        if a.stale_only:
            rows = [r for r in rows if r["stale"]]
        if a.node:
            rows = [r for r in rows if a.node in r["node_id"] or a.node in r["metric"]]
        rep.update(expected=rows[0]["expected"] if rows else _last_session(today).isoformat(), entries=rows,
                   stale_count=sum(r["stale"] for r in rows))
    elif a.cmd == "latest":
        rep.update(graph_file=a.graph_file, **latest(con, a.graph_file, a.as_of))
    return rep


def _jsonable(rep: dict) -> dict:
    """`latest` maps from the loaders hold (as_of, value) pairs or bare values;
    JSON gets them as {"as_of", "value"} objects so a caller needn't know which."""
    if rep["cmd"] == "latest":  # an empty graph still answers with both keys
        rep = {"as_of": None, "nodes": {}, **rep}
    if isinstance(rep.get("latest"), dict):
        rep = {**rep, "latest": {k: ({"as_of": v[0], "value": v[1]} if isinstance(v, tuple) else {"value": v})
                                 for k, v in rep["latest"].items()}}
    return rep


def _print_failed(rep: dict) -> None:
    for f in rep["failed"]:
        print(f"  FAILED {f}")


def _print_text(a, rep: dict) -> None:
    """The human-readable form of a run_command report."""
    if a.cmd == "init":
        print(f"schema ready at {a.db}")
    elif a.cmd == "load-bhavcopy":
        for name, n in rep["files"].items():
            print(f"{name}: {n} rows")
    elif a.cmd == "load-flows":
        print(f"participant_oi: {rep['participant_oi']} rows")
        print(f"fii_dii_daily:  {rep['fii_dii_daily']} rows")
    elif a.cmd == "load-krx-flows":
        print(f"krx-flows: {rep['rows']} rows, latest {rep['as_of']}")
        for m, v in sorted(rep["latest"].items()):
            print(f"  {m:<16} {v:>10,.0f}")
    elif a.cmd == "load-ai-capex" or a.cmd in LOADERS:
        print(f"{a.cmd[5:]}: {rep['rows']} rows")
        _print_failed(rep)
        if s := rep["safari"]:
            # the FRED hand-off: a session agent runs this with the local-mac Safari tools
            print(f"  SAFARI FALLBACK: safari__navigate {s['navigate']}, then safari__js:")
            print("    " + s["js"])
            print(f"  poll safari__js \"{s['poll']}\", save the JSON, then: ingest-fred <file>")
    elif a.cmd == "ingest-fred":
        print(f"fred via safari: {rep['rows']} rows")
    elif a.cmd == "load-etf-premium":
        print(f"etf-premium: {rep['rows']} rows")
        for k, (d, v) in sorted(rep["latest"].items()):
            print(f"  {k:<11} {d}  {v:+.1f}%")
        _print_failed(rep)
    elif a.cmd == "load-kalshi":
        print(f"kalshi {a.event}: {rep['rows']} rows")
        for k, v in sorted(rep["latest"].items(), key=lambda kv: -kv[1]):
            print(f"  {k:<28} {v:5.1f}%")
        _print_failed(rep)
    elif a.cmd == "load-treasury-par":
        print(f"treasury-par: {rep['rows']} rows")
        for m in ("par_2y", "par_10y", "par_30y"):
            if m in rep["latest"]:
                d, v = rep["latest"][m]
                print(f"  {m:<8} {d}  {v:.2f}")
        _print_failed(rep)
    elif a.cmd == "load-cot":
        print(f"cot gold: {rep['rows']} rows")
        for m in ("noncomm_net", "noncomm_net_pct_oi", "open_interest"):
            if m in rep["latest"]:
                d, v = rep["latest"][m]
                print(f"  {m:<20} {d}  {v:,.2f}")
        _print_failed(rep)
    elif a.cmd == "record-amfi-overseas":
        print(rep["rows"], "rows")
    elif a.cmd == "migrate-plugs":
        print(f"plug rows moved to us-macro: {rep['rows']}")
    elif a.cmd in ("record", "set"):
        print(rep["rows"], "row", f"-> {rep['node_id']}/{rep['metric']} [{Path(rep['graph_file']).stem}]")
    elif a.cmd == "set-cadence":
        print(f"{rep['node_id']}/{rep['metric']} cadence = {rep['cadence']}")
    elif a.cmd in ("series", "get"):
        for r in rep["points"]:
            v = r["value"] if r["value"] is not None else r["value_text"]
            print(f"{r['as_of']}  {r['metric']:<34} {v:>14}  {r['unit']:<13} {r['confidence']}")
        if not rep["points"]:
            print(f"no rows for {a.node_id!r}"
                  + (f" metric {a.metric!r}" if a.metric else "")
                  + (f" under {a.graph_file}" if getattr(a, "graph_file", None) else ""))
            for r in rep.get("stored_elsewhere", []):
                print(f"  stored elsewhere: {r['graph_file']} metric={r['metric']}"
                      f" ({r['n']} rows, latest {r['latest']})")
    elif a.cmd == "freshness":
        rows = rep["entries"]
        for r in rows:
            cad = (r['cadence'] or '?') + ('~' if r['cadence_source'] == 'inferred' else '')
            print(f"{'*' if r['stale'] else ' '} {r['as_of']}  {r['node_id']:<30} {r['metric']:<28}"
                  f" {cad:<8} {r['n_rows']:>4}  {r['confidence'] or '-':<9} {r['source']}"
                  f"  [{Path(r['graph_file']).stem}]"
                  + (f"  inferred={r['inferred']}" if "inferred" in r else ""))
        if rows:
            print(f"expected through {rows[0]['expected']} (last NSE session); * = overdue for its cadence"
                  " (~ inferred from stored dates, ? undeclared)")
        else:
            print("no rows")
    elif a.cmd == "latest":
        print(json.dumps({k: rep[k] for k in ("as_of", "nodes") if k in rep}, indent=2))


if __name__ == "__main__":
    main()
