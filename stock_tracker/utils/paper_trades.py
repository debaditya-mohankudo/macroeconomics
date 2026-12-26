"""Paper trades: buy an ETF, sell at +1% net or at a 3% stop, buy again next session.

No order is ever placed; there is no broker code here. Each run fetches
5-minute bars from Yahoo, replays every completed session not yet logged, and
stores the result in `paper_trades.db`. Re-running changes nothing, and a
missed day is caught up on the next run (Yahoo keeps 5-minute bars for about
60 days).

Rules, the same as the 2026-12-26 backtest:
- enter at a session's first price, one trade at a time per ETF, whole units
- target = entry * (1 + 1% + round-trip cost); stop = entry * (1 - 3%)
- a bar that opens beyond a level fills at that open, so gaps cost what they cost
- a bar that touches both levels counts as the stop
- after an exit, enter again at the next session's first price

Trading days come from the bars, not trading_calendar.py, whose holiday list
raises for a year it does not cover.

CLI: uv run python -m stock_tracker.utils.paper_trades run [--notify] | report
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from stock_tracker.utils.fetch import http_get
from stock_tracker.utils.home import data_path

IST = ZoneInfo("Asia/Kolkata")
SYMBOLS = ("GOLDBEES.NS", "SILVERBEES.NS")
START = date(2026, 12, 28)
POT = 50_000.0          # notional rupees per ETF
TARGET_PCT = 1.0        # net of costs
STOP_PCT = 3.0
COST_PCT = 0.3          # assumed round trip, half charged on each side
CLOSE = time(15, 30)
LAST_BAR = time(15, 20)  # a full session has a bar at or after this
SETTLED = time(15, 50)   # Yahoo's NSE bars lag by up to about 15 minutes
MAX_JUMP = 0.40          # a bigger overnight move is a split or bad data
REVIEW_TRADES, REVIEW_DAYS = 10, 90
YAHOO_DAYS = 58

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY, symbol TEXT NOT NULL,
  entry_date TEXT NOT NULL, entry REAL NOT NULL, units INTEGER NOT NULL,
  target REAL NOT NULL, stop REAL NOT NULL,
  exit_time TEXT, exit REAL, reason TEXT, net_pnl REAL, net_pct REAL,
  UNIQUE (symbol, entry_date));
CREATE TABLE IF NOT EXISTS days (
  symbol TEXT NOT NULL, day TEXT NOT NULL, open REAL, close REAL,
  bars INTEGER, equity REAL, hold_equity REAL, note TEXT,
  PRIMARY KEY (symbol, day));
CREATE TABLE IF NOT EXISTS runs (ts TEXT NOT NULL, status TEXT NOT NULL, detail TEXT);
"""

Bar = tuple[datetime, float, float, float, float]


def connect(path: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(Path(path or data_path("paper_trades.db")).expanduser())
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def fetch_bars(symbol: str, since: date, now: datetime) -> list[Bar]:
    """5-minute bars from `since` on. Raises if Yahoo no longer keeps that far back."""
    if (now.date() - since).days > YAHOO_DAYS:
        raise RuntimeError(f"{symbol}: last logged {since}, beyond Yahoo's 5-minute history")
    p1 = int(datetime.combine(since, time(0), tzinfo=IST).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={int(now.timestamp())}&interval=5m")
    raw = http_get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    res = json.loads(raw)["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return [(datetime.fromtimestamp(t, IST), *p)
            for t, *p in zip(res.get("timestamp") or [], q.get("open") or [],
                             q.get("high") or [], q.get("low") or [], q.get("close") or [])
            if None not in p and min(p) > 0]


def completed_sessions(bars: list[Bar], now: datetime) -> list[tuple[date, list[Bar], str]]:
    """(day, bars, note) per finished session. A newest session whose bars stop
    early is held back for a later run; an older short one is used and noted."""
    by_day: dict[date, list[Bar]] = defaultdict(list)
    for b in sorted(bars):
        if b[0].time() < CLOSE:
            by_day[b[0].date()].append(b)
    out = []
    days = sorted(by_day)
    for d in days:
        if d > now.date() or (d == now.date() and now.time() < SETTLED):
            continue
        short = by_day[d][-1][0].time() < LAST_BAR
        if short and d == days[-1]:
            continue
        out.append((d, by_day[d], "short session" if short else ""))
    return out


def _cash(con: sqlite3.Connection, symbol: str) -> float:
    return POT + con.execute("SELECT COALESCE(SUM(net_pnl), 0) FROM trades WHERE symbol=?",
                             (symbol,)).fetchone()[0]


def _net(entry: float, price: float, units: int) -> float:
    return units * (price - entry - (price + entry) * COST_PCT / 200)


def _open_trade(con: sqlite3.Connection, symbol: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM trades WHERE symbol=? AND exit IS NULL", (symbol,)).fetchone()


def process_session(con: sqlite3.Connection, symbol: str, day: date,
                    bars: list[Bar], note: str = "") -> list[str]:
    """Apply one session, in order. Returns the events to report."""
    events = []
    first, close = bars[0][1], bars[-1][4]
    prev = con.execute("SELECT close FROM days WHERE symbol=? ORDER BY day DESC LIMIT 1",
                       (symbol,)).fetchone()
    if prev and abs(first / prev["close"] - 1) > MAX_JUMP:
        raise RuntimeError(f"{symbol} {day}: opens at {first}, previous close {prev['close']}: "
                           "split or bad data, not logged")
    name = symbol.split(".")[0]
    tr = _open_trade(con, symbol)
    if tr is None:
        units = int(_cash(con, symbol) / (first * (1 + COST_PCT / 200)))
        con.execute("INSERT INTO trades (symbol, entry_date, entry, units, target, stop) "
                    "VALUES (?,?,?,?,?,?)",
                    (symbol, day.isoformat(), first, units,
                     first * (1 + (TARGET_PCT + COST_PCT) / 100), first * (1 - STOP_PCT / 100)))
        tr = _open_trade(con, symbol)
        events.append(f"{name} bought {units} @ {first:.2f}")
    for ts, o, h, l, _ in bars:
        if o <= tr["stop"]:
            price, reason = o, "stop (gap)"
        elif o >= tr["target"]:
            price, reason = o, "target (gap)"
        elif l <= tr["stop"]:
            price, reason = tr["stop"], "stop"
        elif h >= tr["target"]:
            price, reason = tr["target"], "target"
        else:
            continue
        pnl = _net(tr["entry"], price, tr["units"])
        pct = 100 * pnl / (tr["units"] * tr["entry"])
        con.execute("UPDATE trades SET exit_time=?, exit=?, reason=?, net_pnl=?, net_pct=? WHERE id=?",
                    (ts.isoformat(), price, reason, pnl, pct, tr["id"]))
        events.append(f"{name} sold @ {price:.2f}, {reason}, {pct:+.1f}%")
        break
    tr = _open_trade(con, symbol)
    equity = _cash(con, symbol) + (_net(tr["entry"], close, tr["units"]) if tr else 0)
    start = con.execute("SELECT open FROM days WHERE symbol=? ORDER BY day LIMIT 1",
                        (symbol,)).fetchone()
    base = start["open"] if start else first
    hold = POT + _net(base, close, int(POT / (base * (1 + COST_PCT / 200))))
    con.execute("INSERT INTO days VALUES (?,?,?,?,?,?,?,?)",
                (symbol, day.isoformat(), first, close, len(bars), equity, hold, note))
    return events


def run(con: sqlite3.Connection, now: datetime | None = None, fetch=fetch_bars) -> dict:
    """Log every completed session not yet logged. One ETF failing does not stop the other."""
    now = now or datetime.now(IST)
    events, errors, logged = [], [], 0
    for symbol in SYMBOLS:
        last = con.execute("SELECT MAX(day) FROM days WHERE symbol=?", (symbol,)).fetchone()[0]
        since = date.fromisoformat(last) + timedelta(days=1) if last else START
        if since > now.date():
            continue
        try:
            for day, bars, note in completed_sessions(fetch(symbol, since, now), now):
                if day < since:
                    continue
                with con:  # a session is logged whole or not at all
                    events += process_session(con, symbol, day, bars, note)
                logged += 1
        except Exception as e:  # recorded and reported, never swallowed
            errors.append(f"{symbol}: {type(e).__name__}: {e}")
    status = "error" if errors else "ok" if logged else "no new session"
    with con:
        con.execute("INSERT INTO runs VALUES (?,?,?)",
                    (now.isoformat(timespec="seconds"), status, "; ".join(errors + events)))
    return {"status": status, "logged": logged, "events": events, "errors": errors}


def summary(con: sqlite3.Connection) -> list[dict]:
    out = []
    for symbol in SYMBOLS:
        last = con.execute("SELECT * FROM days WHERE symbol=? ORDER BY day DESC LIMIT 1",
                           (symbol,)).fetchone()
        if not last:
            continue
        n, wins = con.execute("SELECT COUNT(*), COALESCE(SUM(net_pnl > 0), 0) FROM trades "
                              "WHERE symbol=? AND exit IS NOT NULL", (symbol,)).fetchone()
        first = con.execute("SELECT MIN(day) FROM days WHERE symbol=?", (symbol,)).fetchone()[0]
        age = (date.fromisoformat(last["day"]) - date.fromisoformat(first)).days
        out.append({"symbol": symbol.split(".")[0], "day": last["day"], "closed": n, "wins": wins,
                    "rule_pct": 100 * (last["equity"] / POT - 1),
                    "hold_pct": 100 * (last["hold_equity"] / POT - 1),
                    "review_due": n >= REVIEW_TRADES and age >= REVIEW_DAYS})
    return out


def report(con: sqlite3.Connection) -> str:
    rows = summary(con)
    lines = [f"Paper trades: +{TARGET_PCT:g}% net target, {STOP_PCT:g}% stop, "
             f"Rs {POT:,.0f} notional per ETF, {COST_PCT:g}% assumed costs"]
    if not rows:
        lines.append(f"No session logged yet; starts {START}.")
    for s in rows:
        lines.append(f"{s['symbol']:<11} to {s['day']}  closed {s['closed']}, won {s['wins']}  "
                     f"rule {s['rule_pct']:+.1f}%  hold {s['hold_pct']:+.1f}%"
                     + ("  REVIEW DUE" if s["review_due"] else ""))
    for t in con.execute("SELECT * FROM trades ORDER BY entry_date, symbol"):
        end = (f"{t['exit_time'][:16]} @ {t['exit']:.2f}  {t['reason']:<12} {t['net_pct']:+.2f}%"
               if t["exit"] else f"open, target {t['target']:.2f}, stop {t['stop']:.2f}")
        lines.append(f"  {t['symbol'].split('.')[0]:<11} {t['entry_date']} {t['units']} @ "
                     f"{t['entry']:.2f} -> {end}")
    r = con.execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
    if r:
        lines.append(f"Last run {r['ts']}: {r['status']}" + (f" ({r['detail']})" if r["detail"] else ""))
    return "\n".join(lines)


def notify(con: sqlite3.Connection, result: dict) -> None:
    if result["status"] == "no new session":
        return
    parts = [f"{s['symbol']} rule {s['rule_pct']:+.1f}% vs hold {s['hold_pct']:+.1f}%"
             + (" REVIEW DUE" if s["review_due"] else "") for s in summary(con)]
    text = "; ".join(result["errors"] + result["events"] + parts)
    # argv, not string-built AppleScript: error text can contain quotes
    subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                    "display notification (item 1 of argv) with title (item 2 of argv)",
                    "-e", "end run", text,
                    "Paper trades" + (": ERROR" if result["errors"] else "")],
                   check=False, timeout=15)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run").add_argument("--notify", action="store_true")
    sub.add_parser("report")
    a = ap.parse_args()
    con = connect()
    code = 0
    if a.cmd == "run":
        result = run(con)
        if a.notify:
            notify(con, result)
        code = 1 if result["errors"] else 0
    print(report(con))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
