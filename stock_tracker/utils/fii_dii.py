"""
fii_dii.py -- daily FII/DII cash-market flows from NSE, persisted to SQLite.

NSE's `fiidiiTradeReact` endpoint returns only the latest session, so history
exists only if it is captured. Run `refresh` once per trading day (after ~18:00
IST, when NSE publishes the provisional figures). Older sessions can be
backfilled from a list of daily rows with `seed` (Groww's FII/DII page shows
about 20 sessions; see docs/nse_navigation.md for the Safari pattern).

All values are Rs crore, exchange cash market (NSDL's FPI series differs: it
also counts primary-market issues and block deals).

Public API:
  fetch_today()                 -> list[dict]   latest session from NSE
  upsert(rows, db_path, source) -> int          merge into fii_dii_daily on date_iso
  monthly_totals(db_path)       -> list[dict]   net/buy/sell per calendar month
  upsert_monthly(rows, db_path, source) -> int  source-reported monthly totals (fii_dii_monthly)
  load_rows_json(path)          -> list[dict]   read daily rows from a JSON file
  fetch_participant_oi(date)    -> list[dict]   participant-wise F&O OI for one session
  upsert_participant_oi(rows)   -> int          merge into participant_oi on (date_iso, client_type)
  fetch_stock_fut_oi(date)      -> list[dict]   per-stock futures OI from the UDiFF F&O bhavcopy
  upsert_stock_fut_oi(rows)     -> int          merge into stock_fut_oi on (date_iso, symbol)
  buildup(db, from_iso, to_iso) -> list[dict]   OI-vs-price build-up label per stock between two sessions
  parse_option_chain(cells, ...) -> list[dict]  NSE option-chain page rows -> one row per strike
  upsert_option_chain(rows)     -> int          merge into option_chain_snap on (snap_ts, symbol, expiry, strike)
  chain_walls(snap_ts, ..., expiry) -> dict       top call/put OI strikes for one stored snapshot + expiry
  chain_max_pain(snap_ts, ..., expiry) -> dict    max-pain strike for one stored snapshot + expiry
  capture_chain_safari()        -> dict         snapshot read off the option-chain page open in Safari
  capture_chain_api(*symbols)   -> list[dict]   nearest-expiry rows per index/stock from option-chain-v3, via Safari XHR

Participant-wise OI (NSE's daily fao_participant_oi_DDMMYYYY.csv archive,
no. of contracts, Client / DII / FII / Pro / TOTAL) is the derivatives
counterpart to the cash flows: a cash day where FII and DII nets cancel can
still see FIIs adding index-futures shorts. Unlike fiidiiTradeReact, the
archive keeps history, so any past session can be backfilled.

CLI:
  uv run python -m stock_tracker.utils.fii_dii refresh
  uv run python -m stock_tracker.utils.fii_dii monthly
  uv run python -m stock_tracker.utils.fii_dii seed rows.json [source]
  uv run python -m stock_tracker.utils.fii_dii oi [YYYY-MM-DD ...]   (default: today)
  uv run python -m stock_tracker.utils.fii_dii oi --days N           (last N weekdays)
  uv run python -m stock_tracker.utils.fii_dii stkfut [YYYY-MM-DD ...|--days N]
  uv run python -m stock_tracker.utils.fii_dii buildup [FROM_ISO TO_ISO]   (default: last two stored sessions)
  uv run python -m stock_tracker.utils.fii_dii capture             (read the chain open in Safari, store, print walls)
  uv run python -m stock_tracker.utils.fii_dii chain snap.json      (store a saved page capture, print walls)
  uv run python -m stock_tracker.utils.fii_dii chain-api [SYMBOL ...]  (default NIFTY MIDCPNIFTY; stocks such as PAYTM use type=Equity automatically; nearest expiry via option-chain-v3, needs an nseindia.in tab in Safari)
  uv run python -m stock_tracker.utils.fii_dii walls [SNAP_TS [SYMBOL [EXPIRY]]]  (default: latest snapshot, NIFTY, its latest-stored expiry)
  uv run python -m stock_tracker.utils.fii_dii max_pain [SNAP_TS [SYMBOL [EXPIRY]]]  (same defaults as walls)

Option-chain snapshots are intraday: NSE's api/option-chain-indices is gone
(404) and bare requests are Akamai-blocked, so `chain-api` calls
option-chain-v3 from an nseindia.in Safari tab; otherwise the chain is read off the rendered
#optionChainTable-indices table in Safari (docs/nse_navigation.md) and saved
as {"snap_ts", "symbol", "expiry", "spot", "rows": [[cell, ...], ...]}.
The live chain has no history -- an unsaved snapshot is lost.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests

from stock_tracker.utils import home

DEFAULT_FII_DII_DB = home.data_path("fii_dii.db")

_API = "https://www.nseindia.in/api/fiidiiTradeReact"
_HOME = "https://www.nseindia.in/"
_REFERER = "https://www.nseindia.in/reports/fii-dii"
_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)

_COLS = ("fii_buy", "fii_sell", "fii_net", "dii_buy", "dii_sell", "dii_net")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS fii_dii_daily (
    date_iso   TEXT PRIMARY KEY,
    date       TEXT NOT NULL,
    fii_buy    REAL, fii_sell REAL, fii_net REAL,
    dii_buy    REAL, dii_sell REAL, dii_net REAL,
    source     TEXT,
    fetched_at TEXT NOT NULL
)
"""

_MONTHLY_SCHEMA = """
CREATE TABLE IF NOT EXISTS fii_dii_monthly (
    month      TEXT PRIMARY KEY,
    fii_buy    REAL, fii_sell REAL, fii_net REAL,
    dii_buy    REAL, dii_sell REAL, dii_net REAL,
    source     TEXT,
    fetched_at TEXT NOT NULL
)
"""

_OI_URL = "https://nsearchives.nseindia.in/content/nsccl/fao_participant_oi_{ddmmyyyy}.csv"

_OI_COLS = (
    "fut_idx_long", "fut_idx_short", "fut_stk_long", "fut_stk_short",
    "opt_idx_call_long", "opt_idx_put_long", "opt_idx_call_short", "opt_idx_put_short",
    "opt_stk_call_long", "opt_stk_put_long", "opt_stk_call_short", "opt_stk_put_short",
    "total_long", "total_short",
)

_OI_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS participant_oi (
    date_iso    TEXT NOT NULL,
    client_type TEXT NOT NULL,
    {", ".join(f"{c} INTEGER" for c in _OI_COLS)},
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (date_iso, client_type)
)
"""

_FO_URL = "https://nsearchives.nseindia.in/content/fo/BhavCopy_NSE_FO_0_0_0_{yyyymmdd}_F_0000.csv.zip"

_STKFUT_SCHEMA = """
CREATE TABLE IF NOT EXISTS stock_fut_oi (
    date_iso    TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    oi          INTEGER NOT NULL,   -- shares, summed over all expiries
    notional_cr REAL NOT NULL,      -- sum(OI x settle price) / 1e7
    und_price   REAL,               -- underlying price
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (date_iso, symbol)
)
"""

_CHAIN_COLS = ("ce_oi", "ce_chg_oi", "ce_volume", "ce_iv", "ce_ltp",
               "pe_ltp", "pe_iv", "pe_volume", "pe_chg_oi", "pe_oi")

_CHAIN_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS option_chain_snap (
    snap_ts    TEXT NOT NULL,    -- page's "As on" time, IST, YYYY-MM-DDTHH:MM:SS
    symbol     TEXT NOT NULL,
    expiry     TEXT NOT NULL,    -- YYYY-MM-DD
    strike     REAL NOT NULL,
    spot       REAL,
    {", ".join(f"{c} REAL" for c in _CHAIN_COLS)},  -- OI/volume in contracts, chg vs prior close
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (snap_ts, symbol, expiry, strike)
)
"""

# Page cell index of each _CHAIN_COLS field (cell 11 is the strike; the rest
# are bid/ask quotes and LTP changes, not kept).
_CHAIN_IDX = (1, 2, 3, 4, 5, 17, 18, 19, 20, 21)


def _iso(nse_date: str) -> str:
    return datetime.strptime(nse_date, "%d-%b-%Y").strftime("%Y-%m-%d")


def _fold(items: list[dict]) -> list[dict]:
    """Fold NSE's one-row-per-category payload into one row per session date."""
    by_date: dict[str, dict] = {}
    for item in items:
        row = by_date.setdefault(item["date"], {"date": item["date"], "date_iso": _iso(item["date"])})
        prefix = "fii" if item["category"].upper().startswith("FII") else "dii"
        row[f"{prefix}_buy"] = float(item["buyValue"])
        row[f"{prefix}_sell"] = float(item["sellValue"])
        row[f"{prefix}_net"] = float(item["netValue"])
    return [r for r in by_date.values() if {"fii_net", "dii_net"} <= r.keys()]


def fetch_today() -> list[dict]:
    """Latest session's FII/DII cash flows. NSE is Akamai-gated: the home page
    (which may itself 403) sets the cookies the API checks, and the API also
    wants a browser user agent and a referer."""
    s = requests.Session()
    s.headers.update({"User-Agent": _UA, "Accept": "application/json"})
    s.get(_HOME, timeout=20)
    r = s.get(_API, headers={"Referer": _REFERER}, timeout=20)
    r.raise_for_status()
    return _fold(r.json())


def _connect(db_path: str) -> sqlite3.Connection:
    path = os.path.expanduser(db_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(_SCHEMA)
    conn.execute(_OI_SCHEMA)
    conn.execute(_STKFUT_SCHEMA)
    conn.execute(_MONTHLY_SCHEMA)
    conn.execute(_CHAIN_SCHEMA)
    return conn


def upsert(rows: list[dict], db_path: str = DEFAULT_FII_DII_DB, source: str = "nse") -> int:
    """Insert rows, replacing any existing date_iso. Returns rows written."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = _connect(db_path)
    try:
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO fii_dii_daily "
                "(date_iso, date, fii_buy, fii_sell, fii_net, dii_buy, dii_sell, dii_net, source, fetched_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(r["date_iso"], r["date"], *(r[c] for c in _COLS), source, now) for r in rows],
            )
    finally:
        conn.close()
    return len(rows)


def upsert_monthly(rows: list[dict], db_path: str = DEFAULT_FII_DII_DB, source: str = "groww") -> int:
    """Source-reported monthly totals (e.g. Groww's Monthly tab), keyed by `month`
    (YYYY-MM). Use for months whose daily rows can no longer be backfilled;
    `monthly_totals` (summed from the daily table) stays the per-session view."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = _connect(db_path)
    try:
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO fii_dii_monthly "
                "(month, fii_buy, fii_sell, fii_net, dii_buy, dii_sell, dii_net, source, fetched_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                [(r["month"], *(r[c] for c in _COLS), source, now) for r in rows],
            )
    finally:
        conn.close()
    return len(rows)


def monthly_totals(db_path: str = DEFAULT_FII_DII_DB) -> list[dict]:
    """Net / buy / sell per calendar month, with `sessions` stored.

    `sessions` matters: a month with fewer stored sessions than trading days is
    a partial total, not a comparable monthly figure.
    """
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            "SELECT substr(date_iso, 1, 7) AS month, COUNT(*) AS sessions, "
            "ROUND(SUM(fii_net), 2), ROUND(SUM(dii_net), 2), "
            "ROUND(SUM(fii_buy), 2), ROUND(SUM(fii_sell), 2), "
            "ROUND(SUM(dii_buy), 2), ROUND(SUM(dii_sell), 2) "
            "FROM fii_dii_daily GROUP BY month ORDER BY month"
        )
        keys = ("month", "sessions", "fii_net", "dii_net", "fii_buy", "fii_sell", "dii_buy", "dii_sell")
        return [dict(zip(keys, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def load_rows_json(path: str) -> list[dict]:
    """Daily rows from a JSON list; `date_iso` is derived from `date` (dd-Mon-YYYY)
    when absent. Each row needs the six buy/sell/net fields."""
    with open(os.path.expanduser(path)) as f:
        rows = json.load(f)
    return [{**r, "date_iso": r.get("date_iso") or _iso(r["date"])} for r in rows]


def parse_participant_oi(text: str, date_iso: str) -> list[dict]:
    """Rows of NSE's participant-OI CSV: a title line, a header, then one line
    per client type (Client / DII / FII / Pro / TOTAL) with 14 counts."""
    rows = []
    for line in text.strip().splitlines()[2:]:
        cells = [c.strip() for c in line.split(",")]
        if len(cells) != len(_OI_COLS) + 1:
            continue
        rows.append({"date_iso": date_iso, "client_type": cells[0],
                     **{c: int(v) for c, v in zip(_OI_COLS, cells[1:])}})
    return rows


def fetch_participant_oi(day: date) -> list[dict]:
    """Participant-wise OI for one session; [] when NSE has no file (holiday,
    weekend, or not yet published -- usually out by ~19:00 IST)."""
    r = requests.get(_OI_URL.format(ddmmyyyy=day.strftime("%d%m%Y")),
                     headers={"User-Agent": _UA, "Referer": _HOME}, timeout=20)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return parse_participant_oi(r.text, day.isoformat())


def upsert_participant_oi(rows: list[dict], db_path: str = DEFAULT_FII_DII_DB) -> int:
    """Insert rows, replacing any existing (date_iso, client_type). Returns rows written."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = _connect(db_path)
    try:
        with conn:
            conn.executemany(
                f"INSERT OR REPLACE INTO participant_oi (date_iso, client_type, {', '.join(_OI_COLS)}, fetched_at) "
                f"VALUES ({', '.join('?' * (len(_OI_COLS) + 3))})",
                [(r["date_iso"], r["client_type"], *(r[c] for c in _OI_COLS), now) for r in rows],
            )
    finally:
        conn.close()
    return len(rows)


def parse_stock_fut_oi(csv_text: str, date_iso: str) -> list[dict]:
    """One row per stock from a UDiFF F&O bhavcopy: stock futures (STF) only,
    OI and OI x settlement price summed over expiries."""
    df = pd.read_csv(io.StringIO(csv_text), usecols=[
        "FinInstrmTp", "TckrSymb", "OpnIntrst", "SttlmPric", "UndrlygPric"])
    df = df[df.FinInstrmTp == "STF"].copy()
    df["notional"] = df.OpnIntrst * df.SttlmPric / 1e7
    g = df.groupby("TckrSymb").agg(oi=("OpnIntrst", "sum"), notional_cr=("notional", "sum"),
                                   und_price=("UndrlygPric", "last"))
    return [{"date_iso": date_iso, "symbol": sym, "oi": int(r.oi),
             "notional_cr": round(float(r.notional_cr), 2), "und_price": float(r.und_price)}
            for sym, r in g.iterrows()]


def fetch_stock_fut_oi(day: date) -> list[dict]:
    """Per-stock futures OI for one session; [] when NSE has no file."""
    r = requests.get(_FO_URL.format(yyyymmdd=day.strftime("%Y%m%d")),
                     headers={"User-Agent": _UA, "Referer": _HOME}, timeout=60)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        return parse_stock_fut_oi(z.read(z.namelist()[0]).decode(), day.isoformat())


def upsert_stock_fut_oi(rows: list[dict], db_path: str = DEFAULT_FII_DII_DB) -> int:
    """Insert rows, replacing any existing (date_iso, symbol). Returns rows written."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = _connect(db_path)
    try:
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO stock_fut_oi (date_iso, symbol, oi, notional_cr, und_price, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(r["date_iso"], r["symbol"], r["oi"], r["notional_cr"], r["und_price"], now) for r in rows],
            )
    finally:
        conn.close()
    return len(rows)


def _label(oi_chg_pct: float, px_chg_pct: float) -> str:
    if abs(oi_chg_pct) < 2 and abs(px_chg_pct) < 0.5:
        return "flat"
    return {(True, True): "long_buildup", (True, False): "short_buildup",
            (False, True): "short_covering", (False, False): "long_unwinding"}[(oi_chg_pct > 0, px_chg_pct > 0)]


def buildup(db_path: str = DEFAULT_FII_DII_DB, from_iso: str | None = None, to_iso: str | None = None) -> list[dict]:
    """Per-stock build-up label between two stored sessions (default: the last
    two), sorted by |change in OI value|. Stocks absent from either session
    are dropped."""
    conn = _connect(db_path)
    try:
        if not (from_iso and to_iso):
            dates = [r[0] for r in conn.execute(
                "SELECT DISTINCT date_iso FROM stock_fut_oi ORDER BY date_iso DESC LIMIT 2")]
            if len(dates) < 2:
                return []
            to_iso, from_iso = dates
        q = ("SELECT b.symbol, a.oi, b.oi, a.und_price, b.und_price, a.notional_cr, b.notional_cr "
             "FROM stock_fut_oi a JOIN stock_fut_oi b ON a.symbol = b.symbol "
             "WHERE a.date_iso = ? AND b.date_iso = ? AND a.oi > 0 AND a.und_price > 0")
        out = []
        for sym, oi_a, oi_b, px_a, px_b, n_a, n_b in conn.execute(q, (from_iso, to_iso)):
            oi_chg, px_chg = (oi_b / oi_a - 1) * 100, (px_b / px_a - 1) * 100
            out.append({"symbol": sym, "from": from_iso, "to": to_iso, "oi_chg_pct": round(oi_chg, 1),
                        "px_chg_pct": round(px_chg, 1), "d_notional_cr": round(n_b - n_a, 1),
                        "label": _label(oi_chg, px_chg)})
        return sorted(out, key=lambda r: -abs(r["d_notional_cr"]))
    finally:
        conn.close()


def _print_buildup(rows: list[dict], top: int = 8) -> None:
    if not rows:
        return print("no stock_fut_oi sessions to compare -- run `stkfut` first")
    print(f"{rows[0]['from']} -> {rows[0]['to']}: {len(rows)} stocks")
    for label in ("long_buildup", "short_buildup", "short_covering", "long_unwinding"):
        grp = [r for r in rows if r["label"] == label]
        print(f"\n{label} ({len(grp)} stocks, net dOI value {sum(r['d_notional_cr'] for r in grp):+,.0f} cr)")
        for r in grp[:top]:
            print(f"  {r['symbol']:12}{r['oi_chg_pct']:>7.1f}% OI{r['px_chg_pct']:>7.1f}% px{r['d_notional_cr']:>9.1f} cr")


def _num(cell: str) -> float | None:
    cell = cell.replace(",", "").strip()
    return None if cell in ("", "-") else float(cell)


def parse_option_chain(cells: list[list[str]], snap_ts: str, symbol: str, expiry: str,
                       spot: float | None) -> list[dict]:
    """Rows of the NSE option-chain page table (23 cells each, as innerText)
    into one dict per strike. Rows without a numeric strike are skipped."""
    out = []
    for row in cells:
        if len(row) < 22 or _num(row[11]) is None:
            continue
        out.append({"snap_ts": snap_ts, "symbol": symbol, "expiry": expiry, "strike": _num(row[11]),
                    "spot": spot, **{c: _num(row[i]) for c, i in zip(_CHAIN_COLS, _CHAIN_IDX)}})
    return out


def upsert_option_chain(rows: list[dict], db_path: str = DEFAULT_FII_DII_DB) -> int:
    """Insert rows, replacing any existing (snap_ts, symbol, expiry, strike)."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cols = ("snap_ts", "symbol", "expiry", "strike", "spot", *_CHAIN_COLS)
    conn = _connect(db_path)
    try:
        with conn:
            conn.executemany(
                f"INSERT OR REPLACE INTO option_chain_snap ({', '.join(cols)}, fetched_at) "
                f"VALUES ({', '.join('?' * (len(cols) + 1))})",
                [(*(r[c] for c in cols), now) for r in rows],
            )
    finally:
        conn.close()
    return len(rows)


def _resolve_snap(conn: sqlite3.Connection, snap_ts: str | None, symbol: str,
                  expiry: str | None) -> tuple[str | None, str | None]:
    """Default snap_ts to the latest stored for `symbol`, and expiry to the one
    most recently stored under that snapshot; (None, None) when nothing matches."""
    if not snap_ts:
        snap_ts = conn.execute("SELECT MAX(snap_ts) FROM option_chain_snap WHERE symbol = ?",
                               (symbol,)).fetchone()[0]
    if not snap_ts:
        return None, None
    if not expiry:
        row = conn.execute("SELECT expiry FROM option_chain_snap WHERE snap_ts = ? AND symbol = ? "
                           "ORDER BY fetched_at DESC LIMIT 1", (snap_ts, symbol)).fetchone()
        if not row:
            return None, None
        expiry = row[0]
    return snap_ts, expiry


def chain_walls(snap_ts: str | None = None, symbol: str = "NIFTY", top: int = 3,
                expiry: str | None = None, db_path: str = DEFAULT_FII_DII_DB) -> dict:
    """Top call/put OI strikes and PCR (over the stored strikes) for one
    snapshot and one expiry (defaults: the latest stored snapshot for `symbol`,
    and the expiry most recently stored under it -- one snap_ts can hold several
    expiries, so walls are never pooled across them)."""
    conn = _connect(db_path)
    try:
        snap_ts, expiry = _resolve_snap(conn, snap_ts, symbol, expiry)
        if not snap_ts:
            return {}
        q = ("SELECT strike, {0}_oi, {0}_chg_oi FROM option_chain_snap WHERE snap_ts = ? AND symbol = ? "
             "AND expiry = ? AND {0}_oi IS NOT NULL ORDER BY {0}_oi DESC LIMIT ?")
        ce = conn.execute(q.format("ce"), (snap_ts, symbol, expiry, top)).fetchall()
        pe = conn.execute(q.format("pe"), (snap_ts, symbol, expiry, top)).fetchall()
        spot, ce_tot, pe_tot = conn.execute(
            "SELECT MAX(spot), SUM(ce_oi), SUM(pe_oi) FROM option_chain_snap "
            "WHERE snap_ts = ? AND symbol = ? AND expiry = ?", (snap_ts, symbol, expiry)).fetchone()
        return {"snap_ts": snap_ts, "symbol": symbol, "expiry": expiry, "spot": spot,
                "pcr_oi": round(pe_tot / ce_tot, 3) if ce_tot else None,
                "call_walls": ce, "put_walls": pe}
    finally:
        conn.close()


def max_pain_strike(strikes: list[tuple[float, float, float]]) -> tuple[float, list[tuple[float, float]]]:
    """Max-pain strike from (strike, ce_oi, pe_oi) rows: the settle strike that
    minimises total intrinsic payout to option holders (OI in contracts, so the
    payout is in index points x contracts). Returns (strike, [(strike, payout)])."""
    payouts = []
    for settle, _, _ in strikes:
        pay = sum(max(settle - k, 0) * ce + max(k - settle, 0) * pe for k, ce, pe in strikes)
        payouts.append((settle, pay))
    return min(payouts, key=lambda x: x[1])[0], payouts


def chain_max_pain(snap_ts: str | None = None, symbol: str = "NIFTY", expiry: str | None = None,
                   db_path: str = DEFAULT_FII_DII_DB) -> dict:
    """Max pain for one stored snapshot + expiry (same defaults as chain_walls),
    over the stored strikes only -- a chain captured with a narrow strike window
    gives a window-limited answer."""
    conn = _connect(db_path)
    try:
        snap_ts, expiry = _resolve_snap(conn, snap_ts, symbol, expiry)
        if not snap_ts:
            return {}
        rows = conn.execute("SELECT strike, COALESCE(ce_oi, 0), COALESCE(pe_oi, 0), spot "
                            "FROM option_chain_snap WHERE snap_ts = ? AND symbol = ? AND expiry = ? "
                            "ORDER BY strike", (snap_ts, symbol, expiry)).fetchall()
    finally:
        conn.close()
    if not rows:
        return {}
    strike, payouts = max_pain_strike([r[:3] for r in rows])
    spot = max((r[3] for r in rows if r[3] is not None), default=None)
    return {"snap_ts": snap_ts, "symbol": symbol, "expiry": expiry, "spot": spot, "max_pain": strike,
            "spot_gap": round(spot - strike, 2) if spot is not None else None,
            "strikes": len(rows), "payouts": payouts}


# Reads #optionChainTable-indices plus the "NIFTY <spot> As on <date> <time>"
# header and the selected expiry; dates are returned as ISO.
_CHAIN_JS = r"""(()=>{const t=document.querySelector('#optionChainTable-indices');if(!t)return '';
const m=document.body.innerText.match(/(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY)\s+([\d,.]+)\s+As on\s+(\d\d-\w{3}-\d{4})\s+(\d\d:\d\d:\d\d)/);
const mo={Jan:'01',Feb:'02',Mar:'03',Apr:'04',May:'05',Jun:'06',Jul:'07',Aug:'08',Sep:'09',Oct:'10',Nov:'11',Dec:'12'};
const iso=d=>{const[a,b,c]=d.split('-');return c+'-'+mo[b]+'-'+a};
return JSON.stringify({snap_ts:iso(m[3])+'T'+m[4],symbol:m[1],expiry:iso(document.querySelector('#expirySelect').value),
spot:parseFloat(m[2].replace(/,/g,'')),rows:[...t.querySelectorAll('tbody tr')].map(r=>[...r.cells].map(c=>c.innerText.trim()))})})()"""


def _safari_js(js: str, empty_msg: str) -> str:
    """Run js in the front Safari tab; raise RuntimeError(empty_msg) on empty output."""
    out = subprocess.run(
        ["osascript", "-e", "on run argv", "-e",
         'tell application "Safari" to do JavaScript (item 1 of argv) in current tab of front window',
         "-e", "end run", js],
        capture_output=True, text=True, check=True).stdout.strip()
    if not out:
        raise RuntimeError(empty_msg)
    return out


def capture_chain_safari() -> dict:
    """Snapshot of the option chain open in Safari's front tab
    (nseindia.in/option-chain, loaded and rendered). Needs Safari's
    Develop > Allow JavaScript from Apple Events."""
    return json.loads(_safari_js(
        _CHAIN_JS, "no #optionChainTable-indices in Safari's front tab -- open nseindia.in/option-chain first"))


_INDEX_SYMBOLS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50")

_CHAIN_API_JS = r"""(function(syms,idx){function g(u){var x=new XMLHttpRequest();x.open('GET',u,false);x.send();return JSON.parse(x.responseText)}
var out={};syms.forEach(function(s){var ex=g('/api/option-chain-contract-info?symbol='+s).expiryDates[0];
var t=idx.indexOf(s)<0?'Equity':'Indices';
var r=g('/api/option-chain-v3?type='+t+'&symbol='+s+'&expiry='+encodeURIComponent(ex)).records;
out[s]={expiry:ex,snap_ts:r.timestamp,spot:r.underlyingValue,rows:r.data.map(function(d){var c=d.CE||{},p=d.PE||{};
return [d.strikePrice,c.openInterest,c.changeinOpenInterest,c.totalTradedVolume,c.impliedVolatility,c.lastPrice,
p.lastPrice,p.impliedVolatility,p.totalTradedVolume,p.changeinOpenInterest,p.openInterest]})}});
return JSON.stringify(out)})"""


def capture_chain_api(*symbols: str) -> list[dict]:
    """Nearest-expiry chain rows for each symbol (an index in _INDEX_SYMBOLS,
    otherwise a stock fetched with type=Equity), read from NSE's
    option-chain-v3 API via synchronous XHR in Safari's front tab (any
    nseindia.in page; the session cookies make the call work where a bare
    requests.get is Akamai-blocked). Same row shape as parse_option_chain.
    Needs Safari's Develop > Allow JavaScript from Apple Events."""
    js = f"{_CHAIN_API_JS}({json.dumps(list(symbols or ('NIFTY', 'MIDCPNIFTY')))},{json.dumps(list(_INDEX_SYMBOLS))})"
    out = _safari_js(js, "no result from Safari's front tab -- open an nseindia.in page (e.g. /option-chain) first")
    rows = []
    for sym, d in json.loads(out).items():
        ts = datetime.strptime(d["snap_ts"], "%d-%b-%Y %H:%M:%S").isoformat()
        for r in d["rows"]:
            rows.append({"snap_ts": ts, "symbol": sym, "expiry": _iso(d["expiry"]), "strike": float(r[0]),
                         "spot": d["spot"], **dict(zip(_CHAIN_COLS, (0 if v is None else v for v in r[1:])))})
    return rows


def _store_snapshot(snap: dict) -> None:
    rows = parse_option_chain(snap["rows"], snap["snap_ts"], snap.get("symbol", "NIFTY"),
                              snap["expiry"], snap.get("spot"))
    print(f"stored {upsert_option_chain(rows)} strike(s)")
    _print_walls(chain_walls(snap["snap_ts"], snap.get("symbol", "NIFTY"), expiry=snap["expiry"]))


def _print_walls(w: dict) -> None:
    if not w:
        return print("no option_chain_snap rows -- run `chain` first")
    print(f"{w['symbol']} {w['expiry']} @ {w['snap_ts']}  spot {w['spot']}  PCR(stored strikes) {w['pcr_oi']}")
    for side in ("call_walls", "put_walls"):
        print(f"  {side}: " + ", ".join(f"{k:,.0f} ({oi:,.0f}, {chg:+,.0f})" for k, oi, chg in w[side]))


def _print_max_pain(m: dict) -> None:
    if not m:
        return print("no option_chain_snap rows -- run `chain` first")
    print(f"{m['symbol']} {m['expiry']} @ {m['snap_ts']}  spot {m['spot']}  "
          f"max pain {m['max_pain']:,.0f}  (spot - max pain {m['spot_gap']:+,.2f}; {m['strikes']} stored strikes)")
    for k, pay in sorted(m["payouts"], key=lambda x: x[1])[:3]:
        print(f"  {k:,.0f}: payout {pay:,.0f}")


def _oi_days(args: list[str]) -> list[date]:
    if args[:1] == ["--days"]:
        days, d = [], date.today()
        while len(days) < int(args[1]):
            if d.weekday() < 5:
                days.append(d)
            d -= timedelta(days=1)
        return sorted(days)
    return [date.fromisoformat(a) for a in args] or [date.today()]


def _print_monthly(rows: list[dict]) -> None:
    print(f"{'month':8}{'sess':>5}{'fii_net':>12}{'dii_net':>12}")
    for r in rows:
        print(f"{r['month']:8}{r['sessions']:>5}{r['fii_net']:>12,.2f}{r['dii_net']:>12,.2f}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "refresh"
    if cmd == "refresh":
        rows = fetch_today()
        print(f"upserted {upsert(rows)} session(s): {[r['date'] for r in rows]}")
    elif cmd == "monthly":
        _print_monthly(monthly_totals())
    elif cmd == "seed" and len(sys.argv) > 2:
        src = sys.argv[3] if len(sys.argv) > 3 else "seed"
        print(f"seeded {upsert(load_rows_json(sys.argv[2]), source=src)} row(s) from {sys.argv[2]}")
    elif cmd == "oi":
        for day in _oi_days(sys.argv[2:]):
            rows = fetch_participant_oi(day)
            print(f"{day}: {upsert_participant_oi(rows)} row(s)" if rows else f"{day}: no file")
    elif cmd == "stkfut":
        for day in _oi_days(sys.argv[2:]):
            rows = fetch_stock_fut_oi(day)
            print(f"{day}: {upsert_stock_fut_oi(rows)} stock(s)" if rows else f"{day}: no file")
    elif cmd == "buildup":
        _print_buildup(buildup(from_iso=sys.argv[2] if len(sys.argv) > 3 else None,
                               to_iso=sys.argv[3] if len(sys.argv) > 3 else None))
    elif cmd == "chain" and len(sys.argv) > 2:
        with open(os.path.expanduser(sys.argv[2])) as f:
            _store_snapshot(json.load(f))
    elif cmd == "capture":
        _store_snapshot(capture_chain_safari())
    elif cmd == "chain-api":
        rows = capture_chain_api(*sys.argv[2:])
        print(f"stored {upsert_option_chain(rows)} strike(s)")
        for sym, ts, expiry in sorted({(r["symbol"], r["snap_ts"], r["expiry"]) for r in rows}):
            _print_walls(chain_walls(ts, sym, expiry=expiry))
    elif cmd == "walls":
        a = sys.argv[2:]
        _print_walls(chain_walls(a[0] if a else None, a[1] if len(a) > 1 else "NIFTY",
                                 expiry=a[2] if len(a) > 2 else None))
    elif cmd == "max_pain":
        a = sys.argv[2:]
        _print_max_pain(chain_max_pain(a[0] if a else None, a[1] if len(a) > 1 else "NIFTY",
                                       expiry=a[2] if len(a) > 2 else None))
    else:
        sys.exit(__doc__)
