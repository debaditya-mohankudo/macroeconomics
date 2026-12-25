"""Fill a daily bar whose close Yahoo left blank, from Yahoo's own quote.

After a session ends Yahoo can serve that day's bar with open, high, low and
volume but Close = NaN, for hours (ANT 2026-12-22, BOSCHLTD.NS 2026-12-24). The
chart metadata sent with the same bars already has the close in
`regularMarketPrice`. It is used only when `regularMarketTime` proves it is that
session's final price; otherwise the bar stays NaN and the caller must say so.
"""

from __future__ import annotations

import math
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
    hist.loc[hist.index[-1], "Close"] = close
    return hist, True
