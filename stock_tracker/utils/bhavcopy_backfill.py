"""Paced, resumable backfill of NSE's UDiFF F&O bhavcopy archive into node_metrics.

graph_metrics.load_bhavcopy already turns one bhavcopy into stored basis and
option-chain rows. What was missing was depth: the store held two sessions,
so no threshold applied to nifty_futures_basis or option_chain_positioning
could be calibrated against anything. The archive is published and permanent,
so this is retrieval, not estimation -- the only genuinely new work is the
loop, and a loop over ~431 sessions of someone else's CDN is where the
failure modes live.

Three phases, and the first one does not touch the network:

1. PLAN      every date in the range is checked against trading_calendar
             BEFORE the first fetch, so a year with no NSE_HOLIDAYS_<year>
             list is refused by name up front instead of raising mid-run.
2. RESUME    terminal outcomes already in `backfill_progress` are skipped;
             `failed` dates are retried, so a resumed run heals a partial one.
3. FETCH     paced, bounded retries, circuit breaker, every attempted date
             recorded with its outcome.

Why this does not reuse update_run._fetch_bytes_via_curl, despite sharing its
URL template: that helper passes curl `-f`, which collapses an HTTP 404 into
the same non-zero exit (56) a dropped connection produces. A 404 means NSE
never published that session and the date is *done*; a network fault means
try again. Here the status is read directly off `-w '%{http_code}'` instead,
so the two are different values rather than different substrings of an error
message.

Usage (long -- run it detached, per CLAUDE.md):

    tmux new -d -s backfill 'uv run python -m stock_tracker.utils.bhavcopy_backfill \
        run --start 2025-01-01 --end 2026-09-30'
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .graph_metrics import DEFAULT_DB, INDIA_OPEN, init_db, load_bhavcopy, refresh_parquet
from .trading_calendar import should_skip

FEED = "udiff_fno"
URL = ("https://nsearchives.nseindia.in/content/fo/"
       "BhavCopy_NSE_FO_0_0_0_{yyyymmdd}_F_0000.csv.zip")
FILENAME = "BhavCopy_NSE_FO_0_0_0_{yyyymmdd}_F_0000.csv.zip"

# the range floor: trading_calendar has no NSE_HOLIDAYS_2024, so a 2024 date
# fails the plan phase by design. Named here so the refusal can say why.
EARLIEST = date(2025, 1, 1)

PROGRESS_SCHEMA = """
CREATE TABLE IF NOT EXISTS backfill_progress (
    feed         TEXT NOT NULL,
    as_of        TEXT NOT NULL,
    outcome      TEXT NOT NULL,
    reason       TEXT,
    rows         INTEGER,
    attempted_at TEXT NOT NULL,
    PRIMARY KEY (feed, as_of)
);
"""

# terminal outcomes: a resumed run does not re-attempt these. `failed` is
# absent on purpose -- a transient fault should heal on the next run, and so
# is `not_yet_published`: a 404 on today's session means the file is not out
# yet (NSE publishes post-close, ~18:00 IST), which is the one case where a
# 404 is NOT the archive's final answer. Treating it as terminal would retire
# the newest session permanently on the first run of the day -- which is
# exactly what happened on 2026-10-01 before this distinction existed.
TERMINAL = ("published", "holiday_404", "calendar_skip")


class CircuitBreakerTripped(RuntimeError):
    """Too many consecutive fetch failures -- stopped rather than kept going.

    Grinding through the remaining sessions after the edge has started
    refusing is how a soft rate-limit becomes a hard block, so the run stops
    and says what is left.
    """


def init_progress(con):
    con.executescript(PROGRESS_SCHEMA)
    con.commit()
    return con


def _record(con, as_of: str, outcome: str, reason: str | None = None,
            rows: int | None = None) -> None:
    con.execute(
        "INSERT OR REPLACE INTO backfill_progress"
        " (feed, as_of, outcome, reason, rows, attempted_at) VALUES (?,?,?,?,?,?)",
        (FEED, as_of, outcome, reason, rows,
         datetime.now(timezone.utc).isoformat(timespec="seconds")))
    con.commit()


def progress(con) -> dict[str, dict]:
    """{as_of: {outcome, reason, rows}} for this feed -- the resume record."""
    init_progress(con)
    return {r["as_of"]: {"outcome": r["outcome"], "reason": r["reason"],
                         "rows": r["rows"]}
            for r in con.execute(
                "SELECT as_of, outcome, reason, rows FROM backfill_progress"
                " WHERE feed = ?", (FEED,))}


# ------------------------------------------------------------------ plan

def plan(start: date, end: date) -> tuple[list[date], list[tuple[date, str]]]:
    """(sessions, skipped) for [start, end], with NO network access.

    Every date is run through should_skip first, so an unsupported year
    raises here -- before a single fetch -- naming the missing holiday list.
    That is the whole point of doing this as a separate phase: the
    alternative is discovering it 200 sessions in.
    """
    if start > end:
        raise ValueError(f"start {start} is after end {end}")
    if start < EARLIEST:
        raise ValueError(
            f"start {start} is before {EARLIEST}: trading_calendar.py has no "
            f"NSE_HOLIDAYS_{start.year} list, so holidays in that year cannot be "
            f"told apart from unpublished sessions. Add the list, or start at "
            f"{EARLIEST}.")

    sessions: list[date] = []
    skipped: list[tuple[date, str]] = []
    d = start
    while d <= end:
        skip, reason = should_skip(d, exchange="NSE")  # raises on an unsupported year
        (skipped.append((d, reason)) if skip else sessions.append(d))
        d += timedelta(days=1)
    return sessions, skipped


# ----------------------------------------------------------------- fetch

def fetch_session(d: date, dest: Path, timeout: int = 30) -> tuple[int, str]:
    """Download one session's zip to `dest`. Returns (http_status, detail).

    No `-f`: the status is data here, not an exit code, because a 404 and a
    dropped connection need different handling and curl reports both as exit
    56 when `-f` is in play. A status of 0 means curl never got one at all
    (DNS, timeout, reset) -- a fault, not an answer.
    """
    if shutil.which("curl") is None:
        raise FileNotFoundError("curl not found on PATH")
    url = URL.format(yyyymmdd=d.strftime("%Y%m%d"))
    r = subprocess.run(
        ["curl", "-sS", "-A", "Mozilla/5.0", "--max-time", str(timeout),
         "-o", str(dest), "-w", "%{http_code}", url],
        capture_output=True, text=True)
    try:
        status = int((r.stdout or "0").strip() or 0)
    except ValueError:
        status = 0
    detail = (r.stderr or "").strip()
    if r.returncode != 0 and status in (0, 200):
        # a transport failure; a truncated 200 body is a fault too
        status = 0
        detail = detail or f"curl exit {r.returncode}"
    return status, detail


# ---------------------------------------------------------------- the loop

def backfill(con, start: date, end: date, *, pace: float = 1.5,
             retries: int = 2, breaker: int = 5, timeout: int = 30,
             cache_dir: Path | None = None, graph_file: str = INDIA_OPEN,
             fetch=fetch_session, log=print) -> dict:
    """Load every published session in [start, end]. See module docstring.

    `fetch` is injectable so the loop's branching -- 404 vs fault, retry,
    breaker, resume -- is testable without network. Raises
    CircuitBreakerTripped after `breaker` consecutive failures.
    """
    init_progress(con)
    sessions, skipped = plan(start, end)          # fails fast, no network yet

    done = progress(con)
    for d, reason in skipped:
        if done.get(d.isoformat(), {}).get("outcome") != "calendar_skip":
            _record(con, d.isoformat(), "calendar_skip", reason)

    todo = [d for d in sessions
            if done.get(d.isoformat(), {}).get("outcome") not in TERMINAL]
    tally = {"planned": len(sessions), "skipped_calendar": len(skipped),
             "already_done": len(sessions) - len(todo), "published": 0,
             "holiday_404": 0, "not_yet_published": 0, "failed": 0,
             "rows": 0, "tripped": False}
    log(f"plan: {len(sessions)} sessions, {len(skipped)} non-trading days, "
        f"{tally['already_done']} already recorded, {len(todo)} to fetch")

    if cache_dir:
        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)

    consecutive = 0
    for i, d in enumerate(todo, 1):
        iso = d.isoformat()
        # the temp file is NAMED as NSE names it: load_bhavcopy derives its
        # `source` from path.name, and that string is what makes a re-run an
        # INSERT OR REPLACE over the same key rather than a duplicate row.
        name = FILENAME.format(yyyymmdd=d.strftime("%Y%m%d"))
        tmp = tempfile.TemporaryDirectory() if cache_dir is None else None
        dest = Path(tmp.name if tmp else cache_dir) / name
        try:
            status, detail, outcome, reason, nrows = 0, "", None, None, None
            for attempt in range(retries + 1):
                if attempt:
                    time.sleep(pace * (2 ** attempt))
                status, detail = fetch(d, dest, timeout)
                if status in (200, 404):
                    break
            if status == 404 and d >= date.today():
                outcome = "not_yet_published"
                reason = "HTTP 404 -- NSE publishes post-close (~18:00 IST)"
            elif status == 404:
                outcome, reason = "holiday_404", "HTTP 404 -- not published by NSE"
            elif status == 200:
                nrows = load_bhavcopy(con, dest, graph_file=graph_file)
                outcome, reason = "published", None
            else:
                outcome = "failed"
                reason = f"HTTP {status}" + (f": {detail}" if detail else "")
        except Exception as exc:                  # parse/zip/load failure
            outcome = "failed"
            reason = f"{type(exc).__name__}: {exc}"
        finally:
            if tmp:
                tmp.cleanup()

        _record(con, iso, outcome, reason, nrows)
        tally[outcome] = tally.get(outcome, 0) + 1
        if outcome == "failed":
            consecutive += 1
            log(f"[{i}/{len(todo)}] {iso} FAILED ({consecutive} in a row): {reason}")
            if consecutive >= breaker:
                tally["tripped"] = True
                raise CircuitBreakerTripped(
                    f"{consecutive} consecutive failures, stopped at {iso} with "
                    f"{len(todo) - i} session(s) unattempted. Last: {reason}. "
                    f"Progress is recorded -- rerun the same range to resume.")
        else:
            consecutive = 0
            tally["rows"] += nrows or 0
            log(f"[{i}/{len(todo)}] {iso} {outcome}"
                + (f" {nrows} rows" if nrows else ""))
        if i < len(todo):
            time.sleep(pace)
    return tally


# ------------------------------------------------------------- distribution

def distribution(con, graph_file: str = INDIA_OPEN) -> dict:
    """Basis and PCR distribution over everything stored -- the sample a
    threshold can cite instead of being guessed from one session-pair."""
    def stats(metric: str, source: str | None = None) -> dict | None:
        q = ("SELECT value v, as_of FROM node_metrics WHERE graph_file = ?"
             " AND metric = ? AND value IS NOT NULL")
        args: list = [graph_file, metric]
        if source:
            q += " AND source = ?"
            args.append(source)
        rows = con.execute(q + " ORDER BY as_of", args).fetchall()
        if not rows:
            return None
        vals = sorted(r["v"] for r in rows)
        n = len(vals)
        def pct(p):
            return round(vals[min(n - 1, int(round(p / 100 * (n - 1))))], 3)
        return {"n": n, "first": rows[0]["as_of"], "last": rows[-1]["as_of"],
                "min": round(vals[0], 3), "p10": pct(10), "p25": pct(25),
                "median": pct(50), "p75": pct(75), "p90": pct(90),
                "max": round(vals[-1], 3),
                "mean": round(sum(vals) / n, 3),
                "latest": round(rows[-1]["v"], 3)}

    out = {"graph_file": graph_file,
           "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "metrics": {}}
    for metric, src in (("nifty_near_month_basis", "derived:near_month"),
                        ("nifty_near_month_days_to_expiry", "derived:near_month"),
                        ("banknifty_near_month_basis", "derived:near_month"),
                        ("pcr_oi", None)):
        s = stats(metric, src)
        if s:
            out["metrics"][metric] = s
    return out


# ----------------------------------------------------------------- cli

def main(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=str(DEFAULT_DB))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="validate a range and count sessions, no network")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)

    p = sub.add_parser("run", help="fetch and load a range (resumable)")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--pace", type=float, default=1.5, help="seconds between fetches")
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--breaker", type=int, default=5,
                   help="stop after N consecutive failures")
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--cache-dir", help="keep the zips here instead of discarding them")

    p = sub.add_parser("status", help="progress record, grouped by outcome")
    p.add_argument("--failed", action="store_true", help="list the failed dates")

    p = sub.add_parser("distribution", help="basis/PCR distribution over the store")
    p.add_argument("-o", "--out", help="write JSON here as well as printing it")

    a = ap.parse_args(argv)
    con = init_progress(init_db(a.db))

    if a.cmd == "plan":
        sessions, skipped = plan(date.fromisoformat(a.start), date.fromisoformat(a.end))
        print(f"{len(sessions)} trading sessions, {len(skipped)} non-trading days")
        print(f"range {sessions[0]} .. {sessions[-1]}" if sessions else "no sessions")
    elif a.cmd == "run":
        try:
            t = backfill(con, date.fromisoformat(a.start), date.fromisoformat(a.end),
                         pace=a.pace, retries=a.retries, breaker=a.breaker,
                         timeout=a.timeout, cache_dir=a.cache_dir)
        except CircuitBreakerTripped as exc:
            print(f"CIRCUIT BREAKER: {exc}", file=sys.stderr)
            return 1
        finally:
            refresh_parquet(con)  # once per run, also after a breaker stop or Ctrl-C
        print(json.dumps(t, indent=2))
    elif a.cmd == "status":
        for r in con.execute(
                "SELECT outcome, COUNT(*) n, MIN(as_of) lo, MAX(as_of) hi,"
                " SUM(COALESCE(rows,0)) rows FROM backfill_progress WHERE feed = ?"
                " GROUP BY outcome ORDER BY n DESC", (FEED,)):
            print(f"{r['outcome']:<14} {r['n']:>5}  {r['lo']} .. {r['hi']}"
                  f"  {r['rows']} rows")
        if a.failed:
            for r in con.execute(
                    "SELECT as_of, reason FROM backfill_progress WHERE feed = ?"
                    " AND outcome = 'failed' ORDER BY as_of", (FEED,)):
                print(f"  {r['as_of']}  {r['reason']}")
    elif a.cmd == "distribution":
        d = distribution(con)
        out = json.dumps(d, indent=2)
        print(out)
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(out + "\n")
            print(f"\nwrote {a.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
