#!/usr/bin/env python3
"""
seed_cache.py  —  Download OHLCV data from yfinance and store in SQLite cache.
Usage:
    python seed_cache.py                          # defaults: BOSCHLTD.NS 3y
    python seed_cache.py TCS.NS RELIANCE.NS       # multiple tickers, default period
    python seed_cache.py TCS.NS --period 2y       # custom period
"""

import argparse
import sqlite3

import wyckoff_accumulation_analyzer as W


def download_and_save(ticker: str, period: str) -> int:
    print(f"\n  Downloading {ticker}  [{period}] ...", flush=True)
    try:
        df = W.fetch_data(ticker, period, refresh=True)
    except W.WyckoffDataError as e:
        print(f"  [ERROR] {e}")
        return 0
    print(f"  ✔ {len(df)} bars  ({df.index[0].date()} → {df.index[-1].date()})  saved to {W.DB_PATH}")
    return len(df)


def main():
    parser = argparse.ArgumentParser(description="Seed wyckoff_cache.db with yfinance OHLCV data")
    parser.add_argument("tickers", nargs="*", default=["BOSCHLTD.NS"],
                        help="One or more tickers (e.g. TCS.NS RELIANCE.NS)")
    parser.add_argument("--period", default="3y",
                        help="yfinance period: 1y, 2y, 3y, 5y  [default: 3y]")
    args = parser.parse_args()

    total = 0
    for ticker in args.tickers:
        total += download_and_save(ticker.upper(), args.period)

    # Summary
    W._init_db()
    con = sqlite3.connect(W.DB_PATH)
    rows = con.execute("SELECT ticker, period, COUNT(*) FROM ohlcv_cache GROUP BY ticker, period").fetchall()
    con.close()

    print(f"\n{'='*50}")
    print(f"  Cache summary  ({W.DB_PATH})")
    print(f"{'='*50}")
    for t, p, c in rows:
        print(f"  {t:<20} {p:<6} {c:>4} bars")
    print(f"{'='*50}")
    print(f"  Total bars added this run: {total}\n")


if __name__ == "__main__":
    main()
