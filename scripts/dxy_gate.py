#!/usr/bin/env python3
"""Cheap gate in front of /dxy-rise-odds-signals (task:7cb25fbc).

Compares live inputs with those behind the last completed graph run and prints
  open        something moved, was released or made news: do the full run
  unchanged   nothing did: the last read stands, stop
  incomplete  nothing did, but an input failed: unknown, never "unchanged"

Contract
  * The reference is the newest snapshot followed by a graph row within RUN_WINDOW,
    so finishing a graph run is what moves it; nothing has to be marked by hand.
    Slow drift therefore adds up until it opens the gate.
  * An input that failed at the reference keeps its older value, so it still compares.
  * Falsifier levels live in the graph row's top-level `gate_levels`
    ({"dxy": ["<", 105.0], ...}); this file holds only move thresholds.
  * The snapshot table is append-only and disposable: losing it opens the gate once.

    uv run python scripts/dxy_gate.py            # gate
    uv run python scripts/dxy_gate.py --force    # open regardless, e.g. the user asked for a full run
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sqlite3
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import forecast_ledger as fl  # noqa: E402
from stock_tracker.utils import graph_metrics as gm, home, watch_next_store  # noqa: E402
from stock_tracker.utils.fetch import http_get  # noqa: E402

GRAPH = "dxy-rise-signal-domain.json"
# input -> (threshold, kind). Starting values, to be tuned: wider for thin Polymarket books.
MOVES = {
    "dxy": (0.75, "pct"), "usd_jpy": (1.5, "pct"),
    "fed_jan": (5.0, "abs"), "fed_mar": (5.0, "abs"),
    "ecb_mar": (10.0, "abs"), "boj_mar": (10.0, "abs"),
    "gap_2y": (0.05, "abs"),
}
YAHOO = {"dxy": "DX-Y.NYB", "usd_jpy": "JPY=X"}
KALSHI = {"fed_jan": "KXFEDDECISION-27JAN-H25", "fed_mar": "KXFEDDECISION-27MAR-H25"}
POLYMARKET = {"ecb_mar": "ecb-interest-rates-march-2027",
              "boj_mar": "bank-of-japan-decision-in-march-2027"}
EVENTS = {  # UTC; keep at least one ahead: the gate reports incomplete when the list runs out
    "FOMC minutes (Dec 8-9)": "2026-12-30T19:00:00+00:00",
    "Dec jobs report": "2027-01-08T13:30:00+00:00",
    "Dec CPI": "2027-01-13T13:30:00+00:00",
    "BoJ decision": "2027-01-22T03:00:00+00:00",
    "FOMC decision": "2027-01-27T19:00:00+00:00",
    "ECB decision": "2027-02-04T13:15:00+00:00",
}
ECB_2Y = ("https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y"
          "?lastNObservations=8&format=csvdata")
COT = "https://www.cftc.gov/dea/newcot/FinFutWk.txt"
GAMMA = "https://gamma-api.polymarket.com/events?slug="
QUERIES = ["yen intervention Japan", "Trump Federal Reserve Warsh"]
# An act, not talk: "yen on intervention watch" runs daily while USD/JPY is past 162.
ACTED = re.compile(
    r"^(?=.*\b(yen|japan|tokyo|boj)\b)(?=.*\b(intervened|intervenes|stepped in|steps in|rate checks?"
    r"|(buys|bought) yen|(sells|sold) dollars)\b)"
    r"|^(?=.*\b(fed|federal reserve|warsh)\b)(?=.*\b(fires|fired|firing|removes?|removed|removing|removal|ousts?"
    r"|ousted|sues|sued|lawsuit|indicted|subpoena\w*|executive order|resigns?|resigned|nominates?|nominated)\b)", re.I)
MAX_GAP_AGE = 7     # calendar days: ECB posts next day and shuts 25-26 December
MAX_PRICE_AGE = timedelta(days=4)  # a long weekend
RUN_WINDOW = timedelta(hours=3)

SCHEMA = """CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, gate TEXT NOT NULL,
    seconds REAL NOT NULL, body TEXT NOT NULL)"""


def db_path() -> Path:
    return Path(os.environ.get("DXY_GATE_DB") or home.data_path("dxy_gate.db")).expanduser()


def connect(path=None) -> sqlite3.Connection:
    con = sqlite3.connect(path or db_path())
    con.row_factory = sqlite3.Row
    con.execute(SCHEMA)
    return con


# --- collect ------------------------------------------------------------------

def _get(url: str) -> str:
    for last in (False, True):
        try:
            return http_get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"}).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            if last:
                raise
            time.sleep(2)


def yahoo(symbol: str, now: datetime) -> float:
    q = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=5d&interval=1h"
    meta = json.loads(_get(q))["chart"]["result"][0]["meta"]
    at = datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)
    if now - at > MAX_PRICE_AGE:
        raise ValueError(f"stale, last trade {at:%Y-%m-%d %H:%M}Z")
    return round(float(meta["regularMarketPrice"]), 4)


def polymarket(slug: str) -> float:
    """Mid of the +25bp market, in pct."""
    events = json.loads(_get(GAMMA + slug))
    m = next(m for m in events[0]["markets"] if re.search(r"increase .*\b25 bps", m["question"]))
    if m.get("closed"):
        raise ValueError("market closed: point POLYMARKET at the next meeting")
    return round((float(m["bestBid"]) + float(m["bestAsk"])) * 50, 1)


def kalshi(ticker: str) -> float:
    markets, error = fl._markets(ticker.rsplit("-", 1)[0])
    if error:
        raise ValueError(error)
    p = fl.baseline(next(m for m in markets if m["ticker"] == ticker))
    if p is None:
        raise ValueError("no usable price")
    return p


def gap_2y(now: datetime) -> tuple[str, float]:
    """US par 2y less ECB AAA 2y on the newest date both have."""
    euro = {r["TIME_PERIOD"]: float(r["OBS_VALUE"]) for r in csv.DictReader(_get(ECB_2Y).splitlines())}
    if failed := fl._load(gm.load_treasury_par):
        raise ValueError("; ".join(failed))
    con = gm.init_db()
    try:
        us = dict(con.execute("SELECT as_of, value FROM node_metrics WHERE node_id='us_treasury_yields'"
                              " AND metric='par_2y' AND source=? ORDER BY as_of DESC LIMIT 15",
                              (gm.TREASURY_PAR_SRC,)).fetchall())
        gm.refresh_parquet(con, changed=True)
    finally:
        con.close()
    day = max(euro.keys() & us.keys())
    if (now.date() - date.fromisoformat(day)).days > MAX_GAP_AGE:
        raise ValueError(f"stale, newest common date is {day}")
    return day, round(us[day] - euro[day], 3)


def cot_date() -> str:
    line = next(x for x in _get(COT).splitlines() if x.startswith('"EURO FX - '))
    return next(csv.reader([line]))[2].strip()


def collect(since: datetime, now: datetime) -> dict:
    days = min(7, max(1, math.ceil((now - since).total_seconds() / 86400)))
    with ThreadPoolExecutor(8) as pool:
        jobs = {k: pool.submit(yahoo, s, now) for k, s in YAHOO.items()}
        jobs |= {k: pool.submit(polymarket, s) for k, s in POLYMARKET.items()}
        jobs |= {"gap_2y": pool.submit(gap_2y, now), "cot": pool.submit(cot_date)}
        feeds = [pool.submit(fl._feed, fl.NEWS_URL + urllib.parse.quote(f"{q} when:{days}d")) for q in QUERIES]
        inputs, errors = {}, []

        def take(name, get):
            try:
                inputs[name] = get()
            except Exception as e:  # noqa: BLE001
                errors.append(f"{name}: {type(e).__name__}: {e}")
        for k, t in KALSHI.items():  # one at a time: Kalshi resets parallel connections
            take(k, lambda t=t: kalshi(t))
        for k, job in jobs.items():
            take(k, job.result)
        feeds = [f.result() for f in feeds]
    dates = {}
    if "gap_2y" in inputs:
        dates["gap_2y"], inputs["gap_2y"] = inputs["gap_2y"]
    return {"inputs": inputs, "dates": dates,
            "press": [(w, t, o) for rows, _ in feeds for _, w, t, o in rows],
            "errors": errors + [e for _, e in feeds if e]}


# --- gate ---------------------------------------------------------------------

def crossed(value: float, op: str, level: float) -> bool:
    return value < level if op == "<" else value > level


def gate(ref: dict | None, data: dict, levels: dict | None, now: datetime, force: bool = False) -> dict:
    new, errors = data["inputs"], list(data["errors"])
    reasons = ["requested"] if force else []
    old = ref["inputs"] if ref else {}
    if not ref:
        reasons.append("no snapshot of the last graph run to compare with")
    for k, (limit, kind) in MOVES.items():
        if ref and k in new and k not in old:
            reasons.append(f"{k}: no reference value")
        elif k in new and k in old:
            move = abs(new[k] - old[k]) / (abs(old[k]) / 100 if kind == "pct" else 1)
            if round(move, 6) >= limit:
                reasons.append(f"{k}: {old[k]} -> {new[k]}")
    if not levels:
        errors.append("gate_levels: missing from the graph row, falsifier not tested")
    for k, (op, level) in (levels or {}).items():
        if k not in MOVES:
            errors.append(f"gate_levels: unknown input {k}")
        elif k in new and crossed(new[k], op, level) and not (k in old and crossed(old[k], op, level)):
            reasons.append(f"falsifier: {k} {new[k]} {op} {level}")
    if ref:
        since = datetime.fromisoformat(ref["at"])
        reasons += [f"released: {n}" for n, at in EVENTS.items() if since < datetime.fromisoformat(at) <= now]
        if "cot" in new and new["cot"] != old.get("cot"):
            reasons.append(f"released: COT as of {new['cot']}")
    else:
        since = now - timedelta(days=1)
    if now >= max(datetime.fromisoformat(at) for at in EVENTS.values()):
        errors.append("EVENTS ran out: add the next release dates")
    stories = fl.top_stories(data["press"], since, ref["seen"] if ref else [], ACTED)
    reasons += [f"news ({s['outlets']} outlets): {s['title']}" for s in stories]
    return {"gate": "open" if reasons else "incomplete" if errors else "unchanged",
            "reasons": reasons, "errors": errors, "inputs": {**old, **new},
            "dates": data["dates"],
            "seen": (ref["seen"][-40:] if ref else []) + [s["title"] for s in stories]}


def reference(con, rows: list[dict]) -> dict | None:
    """Newest snapshot that a graph row followed within RUN_WINDOW."""
    done = [datetime.fromisoformat(r["recorded_at"]) for r in rows]
    for s in con.execute("SELECT * FROM snapshots ORDER BY id DESC"):
        at = datetime.fromisoformat(s["at"])
        if any(at < d <= at + RUN_WINDOW for d in done):
            return {"id": s["id"], "at": s["at"], **json.loads(s["body"])}
    return None


def run(con, rows: list[dict], now: datetime | None = None, force: bool = False, collector=collect) -> dict:
    started = time.monotonic()
    now = now or datetime.now(timezone.utc)
    ref = reference(con, rows)
    last = rows[0]
    data = collector(datetime.fromisoformat(ref["at"]) if ref else now - timedelta(days=1), now)
    body = gate(ref, data, last["body"].get("gate_levels"), now, force)
    seconds = round(time.monotonic() - started, 1)
    with con:
        con.execute("INSERT INTO snapshots(at, gate, seconds, body) VALUES (?,?,?,?)",
                    (now.isoformat(), body["gate"], seconds, json.dumps(body, ensure_ascii=False)))
    out = {"gate": body["gate"], "seconds": seconds, "compared_with": ref["at"][:16] + "Z" if ref else None,
           "reasons": body["reasons"], "errors": body["errors"],
           "inputs": {k: {"was": ref["inputs"].get(k) if ref else None, "now": data["inputs"].get(k)}
                      for k in [*MOVES, "cot"]}}
    if body["gate"] != "open":
        out["last_read"] = {"row": last["id"], "as_of": last["body"].get("as_of"),
                            "regime": last["body"].get("regime"), "next": last["body"].get("next")}
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--force", action="store_true", help="open the gate whatever moved")
    a = parser.parse_args(argv)
    con = connect()
    try:
        out = run(con, watch_next_store.history(GRAPH, 200), force=a.force)
    finally:
        con.close()
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
