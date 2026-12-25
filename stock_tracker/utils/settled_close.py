"""Fill a daily bar whose close Yahoo left blank, from Yahoo's own quote.

After a session ends Yahoo can serve that day's bar with open, high, low and
volume but Close = NaN, for hours (ANT 2026-12-22, BOSCHLTD.NS 2026-12-24). The
chart metadata sent with the same bars already has the close in
`regularMarketPrice`. It is used only when `regularMarketTime` proves it is that
session's final price; otherwise the bar stays NaN and the caller must say so.

Readers of daily history use `daily_closes`, or `fill_latest_close` on a frame they
already have: a bare `dropna()` on Close loses the latest session silently.
"""

from __future__ import annotations

import math
import sys
from datetime import date, timedelta

import pandas as pd

# NSE sets the official close in an auction after 15:30 (since 2026-12-07; the
# final print is stamped about 15:38). A quote stamped 15:30 is the last
# continuous trade, not the close.
AUCTION_LAG = {"Asia/Kolkata": timedelta(minutes=5)}


def quoted_close(meta: dict, session: date) -> float | None:
    """The settled close of `session` from yfinance `history_metadata`, or None.

    The session end comes from `currentTradingPeriod`, so an early close (13:00 ET
    on 2026-12-24) needs no calendar. Once Yahoo has moved that period on to a
    later day, `session` is over and its last quote is final.
    """
    tz = meta.get("exchangeTimezoneName")
    regular = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    price, at, end = meta.get("regularMarketPrice"), meta.get("regularMarketTime"), regular.get("end")
    if not tz or not price or not math.isfinite(price) or at is None or end is None:
        return None
    at, end = _local(at, tz), _local(end, tz)
    if at.date() != session or end.date() < session:
        return None
    if end.date() == session and at < end + AUCTION_LAG.get(tz, timedelta(0)):
        return None
    return round(float(price), 2)


def _local(stamp, tz: str) -> pd.Timestamp:
    """yfinance gives epoch seconds or an aware Timestamp, depending on the call."""
    if isinstance(stamp, (int, float)):
        return pd.Timestamp(stamp, unit="s", tz=tz)
    return pd.Timestamp(stamp).tz_convert(tz)


def fill_missing_close(hist: pd.DataFrame, meta: dict | None) -> tuple[pd.DataFrame, bool]:
    """`hist` with a NaN close on its last bar filled when the quote proves it.

    Returns (hist, filled). Earlier bars are never touched, nor is the input.
    """
    if hist.empty or not pd.isna(hist["Close"].iloc[-1]):
        return hist, False
    close = quoted_close(meta or {}, hist.index[-1].date())
    if close is None:
        return hist, False
    hist = hist.copy()
    # no later dividend can have adjusted the newest bar
    for col in {"Close", "Adj Close"} & set(hist.columns):
        hist.loc[hist.index[-1], col] = close
    return hist, True


def fill_latest_close(hist: pd.DataFrame, ticker: str, meta: dict | None = None) -> pd.DataFrame:
    """`hist` with a blank last close filled, or left blank with a warning on stderr.

    Fetch `hist` with auto_adjust=False: with True, yfinance removes a blank bar that
    has no volume (every index), leaving nothing to fill or warn about. `meta` is
    requested only when it is needed and was not passed.
    """
    if hist.empty or not pd.isna(hist["Close"].iloc[-1]):
        return hist
    if meta is None:
        import yfinance as yf
        try:
            tk = yf.Ticker(ticker)
            tk.history(period="5d", auto_adjust=False)
            meta = tk.history_metadata
        except Exception as exc:  # noqa: BLE001 - unproven close, reported below
            print(f"{ticker}: quote request failed: {exc}", file=sys.stderr)
    hist, filled = fill_missing_close(hist, meta)
    if not filled:
        print(f"WARNING {ticker}: Yahoo has no close yet for {hist.index[-1].date()}; "
              "that session is missing from this result", file=sys.stderr)
    return hist


def daily_closes(ticker: str, *, adjusted: bool = False, **window) -> pd.Series:
    """Daily closes from yfinance, the latest filled from the quote when it is blank.

    `window` is passed to `Ticker.history` (period=, start=, end=). `adjusted` gives
    dividend-adjusted closes, the same values as auto_adjust=True.
    """
    import yfinance as yf
    tk = yf.Ticker(ticker)
    hist = tk.history(auto_adjust=False, **window)
    if hist.empty:
        return pd.Series(dtype=float)
    hist = fill_latest_close(hist, ticker, tk.history_metadata or {})
    return hist["Adj Close" if adjusted else "Close"].dropna()
