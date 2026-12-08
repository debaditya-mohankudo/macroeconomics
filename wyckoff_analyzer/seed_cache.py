#!/usr/bin/env python3
"""
seed_cache.py  —  Download OHLCV data from yfinance and store in SQLite cache.
Usage:
    python seed_cache.py                          # defaults: BOSCHLTD.NS 3y
    python seed_cache.py TCS.NS RELIANCE.NS       # multiple tickers, default period
    python seed_cache.py TCS.NS --period 2y       # custom period
"""

import sys
import argparse
import sqlite3
from datetime import datetime

import pandas as pd
import yfinance as yf

DB_PATH = ".wyckoff_cache.db"


def init_db(con: sqlite3.Connection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS ohlcv_cache (
            ticker     TEXT NOT NULL,
            period     TEXT NOT NULL,
            date       TEXT NOT NULL,
            open       REAL, high REAL, low REAL, close REAL, volume REAL,
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (ticker, period, date)
        )
    """)
    con.commit()


def download_and_save(ticker: str, period: str, con: sqlite3.Connection) -> int:
    print(f"\n  Downloading {ticker}  [{period}] ...", flush=True)
    try:
        raw = yf.download(ticker, period=period, auto_adjust=True, progress=False)
    except Exception as e:
        print(f"  [ERROR] {e}")
        return 0

    if raw.empty:
        print(f"  [WARN] No data returned for {ticker}. Check ticker suffix (.NS / .BO).")
        return 0

    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)

    df = raw[["Open", "High", "Low", "Close", "Volume"]].dropna()
    df.index = pd.to_datetime(df.index)
    df.sort_index(inplace=True)

    now = datetime.now().isoformat()
    con.executemany(
        "INSERT OR REPLACE INTO ohlcv_cache VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (ticker, period, str(idx.date()),
             float(r["Open"]), float(r["High"]),
             float(r["Low"]),  float(r["Close"]), float(r["Volume"]), now)
            for idx, r in df.iterrows()
        ],
    )
    con.commit()
    print(f"  ✔ {len(df)} bars  ({df.index[0].date()} → {df.index[-1].date()})  saved to {DB_PATH}")
    return len(df)


def main():
    parser = argparse.ArgumentParser(description="Seed wyckoff_cache.db with yfinance OHLCV data")
    parser.add_argument("tickers", nargs="*", default=["BOSCHLTD.NS"],
                        help="One or more tickers (e.g. TCS.NS RELIANCE.NS)")
    parser.add_argument("--period", default="3y",
                        help="yfinance period: 1y, 2y, 3y, 5y  [default: 3y]")
    args = parser.parse_args()

    con = sqlite3.connect(DB_PATH)
    init_db(con)

    total = 0
    for ticker in args.tickers:
        total += download_and_save(ticker.upper(), args.period, con)

    # Summary
    rows = con.execute("SELECT ticker, period, COUNT(*) FROM ohlcv_cache GROUP BY ticker, period").fetchall()
    con.close()

    print(f"\n{'='*50}")
    print(f"  Cache summary  ({DB_PATH})")
    print(f"{'='*50}")
    for t, p, c in rows:
        print(f"  {t:<20} {p:<6} {c:>4} bars")
    print(f"{'='*50}")
    print(f"  Total bars added this run: {total}\n")


if __name__ == "__main__":
    main()
