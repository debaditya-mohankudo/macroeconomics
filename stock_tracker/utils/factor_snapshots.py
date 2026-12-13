"""Snapshot log for scripts/factor_graph.py runs (schema/factor_snapshots_schema.sql).

`record_snapshot` stores a dated run (evidence, target belief, all marginals,
the weights used). `backfill_outcomes` later fills base_price / ret_1d / ret_5d /
ret_20d from daily closes so beliefs can be checked against outcomes.
Forward returns are measured from the last close on or before `as_of`.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from stock_tracker.utils import home

DEFAULT_DB = home.data_path("factor_snapshots.db")
SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "schema" / "factor_snapshots_schema.sql"
HORIZONS = (1, 5, 20)


def init_db(db_path: str = DEFAULT_DB) -> sqlite3.Connection:
    db_path = os.path.expanduser(db_path)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA_PATH.read_text())
    db.commit()
    return db


def record_snapshot(db, *, slug, graph_file, as_of, target, p_baseline, p_target,
                    evidence, marginals, weights, bp_residual=None) -> bool:
    """Insert one run; returns False if the same (slug, as_of, evidence, weights) is already stored.

    A re-run for the same (slug, as_of, weights) with different evidence replaces
    that day's row (the later run is the corrected one); a different weight table
    still lands its own row, for calibration comparisons.
    """
    evidence_json = json.dumps(evidence, sort_keys=True)
    weights_json = json.dumps(weights, sort_keys=True)
    db.execute("DELETE FROM factor_snapshots WHERE slug=? AND as_of=? AND weights_json=? AND evidence_json<>?",
               (slug, as_of, weights_json, evidence_json))
    cur = db.execute(
        "INSERT OR IGNORE INTO factor_snapshots (slug, graph_file, as_of, created_at, target,"
        " p_baseline, p_target, bp_residual, evidence_json, marginals_json, weights_json)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (slug, graph_file, as_of, datetime.now(timezone.utc).isoformat(), target,
         round(p_baseline, 4), round(p_target, 4), bp_residual,
         evidence_json,
         json.dumps({k: round(v, 4) for k, v in sorted(marginals.items())}),
         weights_json))
    db.commit()
    return cur.rowcount == 1


def fetch_closes(ticker: str, start: date) -> list[tuple[date, float]]:
    """Daily closes from `start` (yfinance). Split out so tests can stub it."""
    import yfinance as yf
    hist = yf.Ticker(ticker).history(start=start.isoformat(), auto_adjust=False)
    return [(i.date(), float(c)) for i, c in hist["Close"].dropna().items()]


def _returns(closes: list[tuple[date, float]], as_of: date) -> dict | None:
    """base_price and forward returns; a horizon is None until enough bars exist."""
    base_idx = max((i for i, (d, _) in enumerate(closes) if d <= as_of), default=None)
    if base_idx is None:
        return None
    base = closes[base_idx][1]
    out = {"base_price": base}
    for h in HORIZONS:
        j = base_idx + h
        out[f"ret_{h}d"] = round(closes[j][1] / base - 1, 5) if j < len(closes) else None
    return out


def backfill_outcomes(db, ticker_for, fetch=fetch_closes) -> int:
    """Fill NULL outcomes for rows whose 20d window may now be complete.
    `ticker_for(slug)` -> yfinance ticker. Returns rows updated.
    A slug with no resolvable ticker (e.g. a thematic/macro graph snapshot
    with no stock_tracker config -- ticker_for raises) is skipped rather than
    aborting the whole backfill; its rows stay NULL until a ticker exists."""
    rows = db.execute("SELECT id, slug, as_of FROM factor_snapshots WHERE ret_20d IS NULL").fetchall()
    earliest: dict[str, date] = {}
    for _, slug, as_of in rows:
        earliest[slug] = min(earliest.get(slug, date.max), date.fromisoformat(as_of))
    cache: dict[str, list] = {}
    skipped: set[str] = set()
    n = 0
    for rid, slug, as_of in rows:
        if slug in skipped:
            continue
        d0 = date.fromisoformat(as_of)
        if slug not in cache:
            try:
                cache[slug] = fetch(ticker_for(slug), earliest[slug] - timedelta(days=10))
            except Exception as e:
                print(f"backfill: skipping slug {slug!r} -- no ticker ({e})")
                skipped.add(slug)
                continue
        r = _returns(cache[slug], d0)
        if r is None:
            continue
        db.execute("UPDATE factor_snapshots SET base_price=?, ret_1d=?, ret_5d=?, ret_20d=?,"
                   " outcome_filled_at=? WHERE id=?",
                   (r["base_price"], r["ret_1d"], r["ret_5d"], r["ret_20d"],
                    datetime.now(timezone.utc).isoformat(), rid))
        n += 1
    db.commit()
    return n
