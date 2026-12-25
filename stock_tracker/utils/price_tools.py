"""Two independent CLI tools for Step 2's manual fallback path (when
mcp__wyckoff-analyzer__update_run(slug) itself errors or is unavailable):
`fetch` gets a live quote via yfinance with no DB dependency, `write`
inserts an already-fetched quote dict into price_history. Splitting them
means a bad/empty quote can be inspected before it's written, and the DB
write doesn't require yfinance to succeed in the same process.

Usage:
    uv run python -m stock_tracker.utils.price_tools fetch <ticker>
    uv run python -m stock_tracker.utils.price_tools write <db_path> <quote-json> <exchange>
"""
import json
import os
import sqlite3
import sys

from stock_tracker.utils.trading_date import effective_trading_datetime, market_close
from stock_tracker.utils.update_run import fetch_live_quote


def write_price(db_path: str, quote: dict, exchange: str) -> dict:
    """Insert `quote` (as returned by fetch_live_quote) into price_history,
    stamped with the correct trading-day date -- not the quote's own `date`
    key, which can be stale in the pre-open window (see trading_date.py).

    Refuses to write while the session is still live (`exchange`'s own
    session hours) -- `quote` in that window is an intraday streaming read,
    not the settled close, and price_history must only ever hold settled
    closes (see update_run.py's update_price() for the same gate on the
    primary path). Also refuses a close filled from Yahoo's quote (see
    settled_close.py) when the bar belongs to an older session: it is that
    session's close, not this one's. Returns {"written": False, ...} instead
    of raising, so a caller polling mid-session gets the quote back for
    inline reporting without a crash."""
    session_dt = effective_trading_datetime(exchange=exchange)
    row = {**quote, "date": session_dt.date().isoformat()}
    if session_dt.time() < market_close(exchange):
        return {**row, "written": False, "reason": "intraday read -- session not yet closed"}
    if quote.get("close_source") == "yahoo_quote" and quote["date"] != row["date"]:
        return {**row, "written": False,
                "reason": f"close is Yahoo's quote for {quote['date']}, not {row['date']}"}

    db = sqlite3.connect(os.path.expanduser(db_path))
    db.execute(
        """INSERT OR REPLACE INTO price_history
           (date, open, high, low, close, volume, pe_ratio, market_cap)
           VALUES (:date, :open, :high, :low, :close, :volume, :pe_ratio, :market_cap)""",
        row,
    )
    db.commit()
    db.close()
    return {**row, "written": True}


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fetch":
        print(json.dumps(fetch_live_quote(sys.argv[2]), indent=2))
    elif cmd == "write":
        print(json.dumps(write_price(sys.argv[2], json.loads(sys.argv[3]), sys.argv[4]), indent=2))
    else:
        raise SystemExit(f"unknown command: {cmd!r} (expected 'fetch' or 'write')")
