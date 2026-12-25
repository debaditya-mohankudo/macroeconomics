"""
commodity_prices.py -- daily OHLCV for commodity futures (yfinance), persisted to SQLite.

Default tickers are silver (SI=F) and gold (GC=F) front-month COMEX futures;
any yfinance ticker works (e.g. GLD/SLV ETFs). `refresh` is incremental: a
ticker already in the DB is re-fetched only from a few days before its last
stored date (so the latest, possibly provisional, bar gets overwritten); a new
ticker gets the full `period`. Upserts on (ticker, date_iso), so re-running is
idempotent.

Public API:
  refresh(tickers, period, db_path) -> dict[str, int]   rows upserted per ticker
  load_closes(ticker, db_path, start) -> list[tuple]    (date_iso, close) ascending
  big_moves(ticker, threshold_pct, db_path) -> list[tuple]  (date_iso, pct) days
                                        with close-to-close move beyond threshold
                                        (negative threshold = falls)

CLI:
  uv run python -m stock_tracker.utils.commodity_prices refresh [--period 2y] [TICKER ...]
  uv run python -m stock_tracker.utils.commodity_prices moves TICKER THRESHOLD_PCT
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from datetime import date, timedelta

import yfinance as yf

from stock_tracker.utils import home
from stock_tracker.utils.settled_close import fill_latest_close

DEFAULT_COMMODITY_DB = home.data_path("commodity_prices.db")
DEFAULT_TICKERS = ("SI=F", "GC=F")
_OVERLAP_DAYS = 5

_SCHEMA = """
CREATE TABLE IF NOT EXISTS commodity_daily (
    ticker   TEXT NOT NULL,
    date_iso TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL NOT NULL, volume REAL,
    PRIMARY KEY (ticker, date_iso)
)
"""


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(os.path.expanduser(db_path))
    conn.execute(_SCHEMA)
    return conn


def refresh(tickers=DEFAULT_TICKERS, period: str = "2y",
            db_path: str = DEFAULT_COMMODITY_DB) -> dict[str, int]:
    out = {}
    with _connect(db_path) as conn:
        for t in tickers:
            (last,) = conn.execute(
                "SELECT MAX(date_iso) FROM commodity_daily WHERE ticker=?", (t,)).fetchone()
            if last:
                start = date.fromisoformat(last) - timedelta(days=_OVERLAP_DAYS)
                df = yf.download(t, start=start.isoformat(), progress=False, auto_adjust=False)
            else:
                df = yf.download(t, period=period, progress=False, auto_adjust=False)
            if df.empty:
                out[t] = 0
                continue
            if hasattr(df.columns, "levels"):
                df.columns = df.columns.get_level_values(0)
            rows = [
                (t, idx.date().isoformat(), float(r["Open"]), float(r["High"]),
                 float(r["Low"]), float(r["Close"]), float(r["Volume"]))
                for idx, r in fill_latest_close(df, t).dropna(subset=["Close"]).iterrows()
            ]
            conn.executemany(
                "INSERT OR REPLACE INTO commodity_daily VALUES (?,?,?,?,?,?,?)", rows)
            out[t] = len(rows)
    return out


def load_closes(ticker: str, db_path: str = DEFAULT_COMMODITY_DB,
                start: str = "") -> list[tuple]:
    with _connect(db_path) as conn:
        return conn.execute(
            "SELECT date_iso, close FROM commodity_daily WHERE ticker=? AND date_iso>=? "
            "ORDER BY date_iso", (ticker, start)).fetchall()


def big_moves(ticker: str, threshold_pct: float,
              db_path: str = DEFAULT_COMMODITY_DB) -> list[tuple]:
    closes = load_closes(ticker, db_path)
    moves = []
    for (_, prev), (d, cur) in zip(closes, closes[1:]):
        pct = (cur / prev - 1) * 100
        if (threshold_pct < 0 and pct <= threshold_pct) or (threshold_pct >= 0 and pct >= threshold_pct):
            moves.append((d, round(pct, 2)))
    return moves


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh")
    r.add_argument("tickers", nargs="*", default=list(DEFAULT_TICKERS))
    r.add_argument("--period", default="2y")
    m = sub.add_parser("moves")
    m.add_argument("ticker")
    m.add_argument("threshold", type=float)
    a = p.parse_args()
    if a.cmd == "refresh":
        for t, n in refresh(a.tickers, a.period).items():
            print(f"{t}: {n} rows")
    else:
        moves = big_moves(a.ticker, a.threshold)
        print(f"{len(moves)} days")
        for d, pct in moves:
            print(d, pct)


if __name__ == "__main__":
    main()
