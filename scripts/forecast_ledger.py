#!/usr/bin/env python3
"""Forecast ledger: a gated, scored alternative to re-reading the Fed graph each run.

Pilot (task:816b0fce) beside /fed-rate-hike-odds through the 2027-01-27 FOMC.

  run      collect inputs, resolve settled questions, then gate:
             judge       something moved, landed or was published: judge it
             unchanged   nothing did; stop
             incomplete  nothing did, but an input failed or is stale; or no price at all
  judge    keep the market baseline or override it (reason + falsifier required)
  report   gate counts, Brier of overrides vs baseline, unchanged runs to audit

Contract
  * A question is a Kalshi market: its mid price is the baseline and its settled
    `result` is the outcome, so neither is typed in by hand.
  * Inputs are compared with the last fully JUDGED run, not the last run, so slow
    drift adds up until it opens the gate.
  * A judgment is refused once its run is over MAX_JUDGE_AGE old or the question
    has closed: later news against an old baseline would flatter the override.
  * Tables are append-only.

    uv run python scripts/forecast_ledger.py run
    uv run python scripts/forecast_ledger.py judge RUN_ID --keep-rest
    uv run python scripts/forecast_ledger.py judge RUN_ID --question TICKER \\
        --override 80 --reason "..." --falsifier "..."
"""
from __future__ import annotations

import argparse
import email.utils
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

import overnight_headlines as news  # noqa: E402
from stock_tracker.utils import graph_metrics as gm, home, watch_next_store  # noqa: E402

FED_GRAPH = "fed-rate-hike-signal-domain.json"
QUESTIONS = {
    "KXU3-26DEC-T3.9": "Dec 2026 unemployment rate above 3.9%?",
    "KXCPICORE-26DEC-T0.1": "Dec 2026 core CPI above +0.1% m/m?",
    "KXCPICORE-26DEC-T0.2": "Dec 2026 core CPI above +0.2% m/m?",
    "KXFEDDECISION-27JAN-H25": "+25bp at the Jan 26-27 FOMC?",
    "KXFEDDECISION-27MAR-H25": "+25bp at the March 2027 FOMC?",
}
ODDS_MOVE = 5.0  # percentage points
# (node, metric, source) -> threshold, "abs" in the metric's unit or "pct" of the old
# value. Each sits just above the 80th percentile daily move stored for
# Oct-Dec 2026. Brent also has to clear a front-contract roll (6% on 2026-12-22/23).
INPUTS = {
    ("us_treasury_yields", "par_2y", gm.TREASURY_PAR_SRC): (0.08, "abs"),
    ("inflation_expectations", "breakeven5", "fred:T5YIE"): (0.06, "abs"),
    ("corporate_credit_spreads", "hy_oas", "fred:BAMLH0A0HYM2"): (0.10, "abs"),
    ("crude_oil_price", "brent_close", "yfinance"): (8.0, "pct"),
}
MAX_INPUT_AGE = 5  # calendar days: covers a holiday weekend plus FRED's one-day lag
EVENTS = {  # UTC; a passed event opens the gate even before a price moves
    "FOMC minutes (Dec 8-9)": "2026-12-30T19:00:00+00:00",
    "Dec jobs report": "2027-01-08T13:30:00+00:00",
    "Dec CPI": "2027-01-13T13:30:00+00:00",
    "FOMC decision": "2027-01-27T19:00:00+00:00",
}
FED_FEEDS = ["https://www.federalreserve.gov/feeds/press_monetary.xml",
             "https://www.federalreserve.gov/feeds/speeches.xml"]
NEWS_QUERIES = ["Fed president rate hike", "Federal Reserve interest rates"]
NEWS_URL = "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="
NEWS_OUTLETS = 5  # one story carried by this many outlets opens the gate
FED_WORDS = re.compile(r"\b(fed|fomc|federal reserve|rate hikes?|powell|warsh)\b", re.I)
MAX_JUDGE_AGE = timedelta(hours=2)
RESULT_GRACE = timedelta(days=3)

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, gate TEXT NOT NULL,
    seconds REAL NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id),
    ticker TEXT NOT NULL, at TEXT NOT NULL, baseline REAL NOT NULL, override REAL,
    reason TEXT, falsifier TEXT, UNIQUE(run_id, ticker));
CREATE TABLE IF NOT EXISTS resolutions (
    ticker TEXT PRIMARY KEY, at TEXT NOT NULL, outcome INTEGER NOT NULL);
"""


class LedgerError(RuntimeError):
    pass


def db_path() -> Path:
    return Path(os.environ.get("FORECAST_LEDGER_DB") or home.data_path("forecast_ledger.db")).expanduser()


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or db_path())
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def backup(con) -> None:
    """Copy the live ledger beside the other DB backups; a test or override DB is not copied."""
    if os.environ.get("FORECAST_LEDGER_DB"):
        return
    try:
        out = sqlite3.connect(watch_next_store.BACKUP_DIR / "forecast_ledger_backup.sqlite")
        with out:
            con.backup(out)
        out.close()
    except sqlite3.Error as e:
        print(f"warning: backup failed: {e}", file=sys.stderr)


# --- collect ------------------------------------------------------------------

def baseline(market: dict) -> float | None:
    """Mid price in pct; the last trade when the book is one-sided or over 10 cents wide."""
    bid, ask, last = (float(market.get(k) or 0) for k in
                      ("yes_bid_dollars", "yes_ask_dollars", "last_price_dollars"))
    if bid > 0 and 0 < ask - bid <= 0.10:
        return round((bid + ask) * 50, 1)
    return round(last * 100, 1) if last > 0 else None


def _load(loader, **kw) -> list[str]:
    """Run one graph_metrics loader on its own connection; returns its failures."""
    con = gm.init_db()
    try:
        return list(loader(con, **kw)["failed"])
    except Exception as e:  # noqa: BLE001
        return [f"{loader.__name__}: {e}"]
    finally:
        con.close()


def _markets(event: str):
    for wait in (2, None):
        try:
            return gm._kalshi_fetch(event), None
        except Exception as e:  # noqa: BLE001
            if wait is None:
                return [], f"kalshi {event}: {e}"
            time.sleep(wait)


def _feed(url: str):
    """([(guid, published, title, outlet)], error)"""
    try:
        items = news.fetch(url)
    except Exception as e:  # noqa: BLE001
        return [], f"feed {url[:70]}: {e}"
    rows = []
    for i in items:
        try:
            when = email.utils.parsedate_to_datetime((i.findtext("pubDate") or "").strip())
        except (TypeError, ValueError):
            continue
        outlet = i.findtext("source") or "Federal Reserve"
        title = (i.findtext("title") or "").strip().removesuffix(f" - {outlet}")
        rows.append(((i.findtext("guid") or title).strip(), when, title, outlet))
    return rows, None if rows else f"feed {url[:70]}: no items"


def collect(tickers: list[str], since: datetime, now: datetime) -> dict:
    """Everything the gate reads, fetched concurrently except Kalshi. No judgment here."""
    events = sorted({t.rsplit("-", 1)[0] for t in tickers})
    days = min(7, max(1, math.ceil((now - since).total_seconds() / 86400)))
    urls = [NEWS_URL + urllib.parse.quote(f"{q} when:{days}d") for q in NEWS_QUERIES]
    with ThreadPoolExecutor(8) as pool:
        # the ACM workbook is 10 MB and no gate input uses it
        loads = [pool.submit(_load, gm.load_us_macro, fetch_acm=lambda s: []),
                 pool.submit(_load, gm.load_fed), pool.submit(_load, gm.load_treasury_par)]
        feeds = [pool.submit(_feed, u) for u in FED_FEEDS + urls]
        books = [_markets(e) for e in events]  # one at a time: Kalshi resets parallel connections
        feeds = [f.result() for f in feeds]
        fed, press = feeds[:len(FED_FEEDS)], feeds[len(FED_FEEDS):]
        # a failed loader leaves yesterday's level in the store, which would read as "no move"
        errors = [f for x in loads for f in x.result()]
    errors += [e for _, e in books + fed + press if e]
    for event, (markets, _) in zip(events, books):
        if markets and event.startswith("KXFEDDECISION"):  # keep the shared store's odds current
            errors += _load(gm.load_kalshi, event=event, fetch=lambda _e, m=markets: m)
    con = gm.init_db()
    levels = {}
    for node, metric, source in INPUTS:
        row = con.execute("SELECT as_of, value FROM node_metrics WHERE node_id=? AND metric=? AND source=?"
                          " ORDER BY as_of DESC LIMIT 1", (node, metric, source)).fetchone()
        if row:
            levels[metric] = [row["as_of"], row["value"]]
    gm.refresh_parquet(con, changed=True)  # the loaders above wrote on their own connections
    con.close()
    return {"markets": {m["ticker"]: m for ms, _ in books for m in ms}, "levels": levels,
            "fed_items": [[g, w.isoformat(), t] for rows, _ in fed for g, w, t, _ in rows],
            "press": [(w, t, o) for rows, _ in press for _, w, t, o in rows],
            "errors": errors}


# --- gate ---------------------------------------------------------------------

def top_stories(press, since: datetime, seen: list[str], match: re.Pattern = FED_WORDS) -> list[dict]:
    """Stories on `match` first published after `since`, carried widely, and not a rewrite of a seen one."""
    old = [news.words(t) for t in seen]
    rows, titles = [], set()
    for when, title, outlet in press:
        if when > since and title not in titles:
            titles.add(title)
            rows.append((when, title, outlet))
    out = []
    for g in news.cluster(rows):
        repeat = any(len(g["key"] & k) >= 3 and len(g["key"] & k) / max(1, min(len(g["key"]), len(k))) >= 0.4
                     for k in old)
        if len(g["outlets"]) >= NEWS_OUTLETS and match.search(g["title"]) and not repeat:
            out.append({"title": g["title"], "outlets": len(g["outlets"])})
    return out


def gate(ref: dict | None, data: dict, open_tickers: list[str], now: datetime) -> dict:
    """The run body. `ref` is the last fully judged run ({at, **body}) or None."""
    errors = list(data["errors"])
    odds, levels = {}, data["levels"]
    for t in open_tickers:
        m = data["markets"].get(t)
        p = baseline(m) if m else None
        if p is None:
            errors.append(f"{t}: no usable price")
        else:
            odds[t] = p
    for (_, metric, _), _ in INPUTS.items():
        if metric not in levels:
            errors.append(f"{metric}: no stored value")
        elif (now.date() - date.fromisoformat(levels[metric][0])).days > MAX_INPUT_AGE:
            errors.append(f"{metric}: stale, newest is {levels[metric][0]}")

    since = datetime.fromisoformat(ref["at"]) if ref else now - timedelta(days=1)
    known = {i[0] for i in ref["fed_items"]} if ref else set()
    fresh = [i for i in data["fed_items"]
             if (i[0] not in known if known else datetime.fromisoformat(i[1]) > since)]
    stories = top_stories(data["press"], since, ref["seen_stories"] if ref else [])

    reasons = [] if ref else ["first run: no judged run to compare with"]
    if ref:
        for t, p in odds.items():
            if t not in ref["odds"]:
                reasons.append(f"{t}: new question")
            elif abs(p - ref["odds"][t]) >= ODDS_MOVE:
                reasons.append(f"{t}: {ref['odds'][t]} -> {p}")
        for (_, metric, _), (limit, kind) in INPUTS.items():
            if metric in levels and metric in ref["levels"]:
                old, new = ref["levels"][metric][1], levels[metric][1]
                move = abs(new - old) / (abs(old) / 100 if kind == "pct" else 1)
                if round(move, 6) >= limit:
                    reasons.append(f"{metric}: {old} -> {new}")
        reasons += [f"event: {name}" for name, at in EVENTS.items()
                    if since < datetime.fromisoformat(at) <= now]
    reasons += [f"Fed: {i[2]}" for i in fresh]
    reasons += [f"news ({s['outlets']} outlets): {s['title']}" for s in stories]
    # without a price there is no baseline, so nothing can be judged however much moved
    return {"gate": "judge" if reasons and odds else "incomplete" if errors else "unchanged",
            "reasons": reasons, "errors": errors, "odds": odds, "levels": levels,
            "fed_items": data["fed_items"] or (ref["fed_items"] if ref else []),
            "seen_stories": ([] if not ref else ref["seen_stories"][-40:]) + [s["title"] for s in stories]}


# --- store --------------------------------------------------------------------

def last_judged(con) -> dict | None:
    for r in con.execute("SELECT * FROM runs WHERE gate='judge' ORDER BY id DESC"):
        body = json.loads(r["body"])
        done = {f["ticker"] for f in con.execute("SELECT ticker FROM forecasts WHERE run_id=?", (r["id"],))}
        if body["odds"] and set(body["odds"]) <= done:
            return {"id": r["id"], "at": r["at"], **body}
    return None


def closes_at(market: dict) -> datetime:
    return datetime.fromisoformat(market["close_time"].replace("Z", "+00:00"))


def resolve(con, markets: dict, now: datetime) -> tuple[dict, list[str]]:
    """Store settled outcomes. Returns (newly resolved, errors for overdue ones)."""
    done = {r["ticker"] for r in con.execute("SELECT ticker FROM resolutions")}
    new, errors = {}, []
    for t in QUESTIONS:
        m = markets.get(t)
        if t in done or not m:
            continue
        if m.get("result") in ("yes", "no"):
            new[t] = int(m["result"] == "yes")
            con.execute("INSERT INTO resolutions VALUES (?,?,?)", (t, now.isoformat(), new[t]))
        elif now > closes_at(m) + RESULT_GRACE:
            errors.append(f"{t}: closed {m['close_time']} but Kalshi shows no result")
    con.commit()
    return new, errors


def run(con, now: datetime | None = None, collector=collect) -> dict:
    started = time.monotonic()
    now = now or datetime.now(timezone.utc)
    ref = last_judged(con)
    done = {r["ticker"] for r in con.execute("SELECT ticker FROM resolutions")}
    pending = [t for t in QUESTIONS if t not in done]
    if not pending:
        raise LedgerError("every question has resolved: read `report`, or add questions")
    data = collector(pending, datetime.fromisoformat(ref["at"]) if ref else now - timedelta(days=1), now)
    resolved, overdue = resolve(con, data["markets"], now)
    data["errors"] = data["errors"] + overdue
    still_open = [t for t in pending if t not in resolved
                  and not (t in data["markets"] and closes_at(data["markets"][t]) <= now)]
    body = gate(ref, data, still_open, now)
    body["closes"] = {t: closes_at(data["markets"][t]).isoformat() for t in body["odds"]}
    seconds = round(time.monotonic() - started, 1)
    with con:
        run_id = con.execute("INSERT INTO runs(at, gate, seconds, body) VALUES (?,?,?,?)",
                             (now.isoformat(), body["gate"], seconds,
                              json.dumps(body, ensure_ascii=False))).lastrowid
    out = {"run": run_id, "gate": body["gate"], "seconds": seconds,
           "compared_with": f"run {ref['id']} at {ref['at'][:16]}" if ref else None,
           "reasons": body["reasons"], "errors": body["errors"], "resolved": resolved}
    if body["gate"] != "unchanged":
        out["questions"] = [{"ticker": t, "question": QUESTIONS[t], "baseline": p,
                             "at_last_judgment": ref["odds"].get(t) if ref else None}
                            for t, p in body["odds"].items()]
        out["levels"] = body["levels"]
    return out


def judge(con, run_id: int, ticker: str | None = None, override: float | None = None,
          reason: str = "", falsifier: str = "", now: datetime | None = None) -> list[dict]:
    """One override, one keep, or (ticker None) keep the baseline on every unjudged question."""
    now = now or datetime.now(timezone.utc)
    r = con.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not r:
        raise LedgerError(f"no run {run_id}")
    if r["gate"] != "judge":
        raise LedgerError(f"run {run_id} is {r['gate']}: there is nothing to judge")
    if now - datetime.fromisoformat(r["at"]) > MAX_JUDGE_AGE:
        raise LedgerError(f"run {run_id} is over {MAX_JUDGE_AGE} old: its baseline is stale, run again")
    body = json.loads(r["body"])
    done = {f["ticker"] for f in con.execute("SELECT ticker FROM forecasts WHERE run_id=?", (run_id,))}
    if ticker is None:
        if override is not None:
            raise LedgerError("an override needs --question")
        todo = [t for t in body["odds"] if t not in done]
    else:
        if ticker not in body["odds"]:
            raise LedgerError(f"{ticker} has no baseline in run {run_id}; it has {list(body['odds'])}")
        if ticker in done:
            raise LedgerError(f"{ticker} is already judged in run {run_id}")
        todo = [ticker]
    if override is not None:
        if not 0 <= override <= 100:
            raise LedgerError("override is a percentage, 0 to 100")
        if not (reason.strip() and falsifier.strip()):
            raise LedgerError("an override needs one --reason and one --falsifier")
    closed = [t for t in todo if datetime.fromisoformat(body["closes"][t]) <= now]
    if closed:
        raise LedgerError(f"closed since the run: {closed}; run again")
    rows = [(run_id, t, now.isoformat(), body["odds"][t], override, reason or None, falsifier or None)
            for t in todo]
    with con:
        con.executemany("INSERT INTO forecasts(run_id, ticker, at, baseline, override, reason, falsifier)"
                        " VALUES (?,?,?,?,?,?,?)", rows)
    return [{"ticker": x[1], "baseline": x[3], "override": x[4]} for x in rows]


# --- report -------------------------------------------------------------------

def report(con, graph_rows: list[dict] | None = None) -> dict:
    """Scores are averaged within a question first: repeat forecasts of one question are not
    independent, so `questions`, not `overrides`, is the sample size."""
    scored: dict[str, list[tuple[float, float]]] = {}
    for f in con.execute("SELECT f.*, r.outcome FROM forecasts f JOIN resolutions r USING (ticker)"
                         " WHERE override IS NOT NULL"):
        scored.setdefault(f["ticker"], []).append(((f["baseline"] / 100 - f["outcome"]) ** 2,
                                                   (f["override"] / 100 - f["outcome"]) ** 2))
    per = {t: {"overrides": len(v), "baseline_brier": round(sum(b for b, _ in v) / len(v), 4),
               "override_brier": round(sum(o for _, o in v) / len(v), 4)} for t, v in scored.items()}
    runs = con.execute("SELECT id, at, gate, seconds FROM runs ORDER BY id").fetchall()
    counts: dict[str, int] = {}
    for r in runs:
        counts[r["gate"]] = counts.get(r["gate"], 0) + 1
    audit = []
    for r in runs:
        if r["gate"] != "unchanged":
            continue
        at = datetime.fromisoformat(r["at"])
        near = [g["id"] for g in graph_rows or []
                if abs(datetime.fromisoformat(g["recorded_at"]) - at) <= timedelta(hours=12)]
        audit.append({"run": r["id"], "at": r["at"][:16], "fed_graph_rows": near})
    return {"runs": counts, "mean_seconds": round(sum(r["seconds"] for r in runs) / len(runs), 1) if runs else None,
            "resolved": {r["ticker"]: r["outcome"] for r in con.execute("SELECT * FROM resolutions")},
            "scored_questions": len(per), "per_question": per,
            "mean_baseline_brier": round(sum(p["baseline_brier"] for p in per.values()) / len(per), 4) if per else None,
            "mean_override_brier": round(sum(p["override_brier"] for p in per.values()) / len(per), 4) if per else None,
            "unchanged_runs_to_audit": audit}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="collect, resolve and gate")
    j = sub.add_parser("judge", help="keep or override the baseline of a run")
    j.add_argument("run_id", type=int)
    which = j.add_mutually_exclusive_group(required=True)
    which.add_argument("--question", help="Kalshi ticker; without --override the baseline is kept")
    which.add_argument("--keep-rest", action="store_true", help="keep the baseline on every unjudged question")
    j.add_argument("--override", type=float, help="your probability in percent")
    j.add_argument("--reason", default="")
    j.add_argument("--falsifier", default="")
    sub.add_parser("report", help="gate counts, Brier scores, runs to audit")
    a = parser.parse_args(argv)
    con = connect()
    try:
        if a.cmd == "run":
            out = run(con)
        elif a.cmd == "judge":
            out = judge(con, a.run_id, a.question, a.override, a.reason, a.falsifier)
        else:
            out = report(con, watch_next_store.history(FED_GRAPH, 200))
        if a.cmd != "report":
            backup(con)
    except LedgerError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        con.close()
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
