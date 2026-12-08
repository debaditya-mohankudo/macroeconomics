"""Trading-day-aware date resolution for exchange data fetches.

A fetch that runs between an exchange's close on day D and its open on day
D+1 (i.e. after D's close, before D+1's open) still returns D's closing
session data from yfinance/the archive -- not "today's" data. Using plain
`date.today()` to stamp DB rows in that window silently mislabels the row
with the wrong date. `effective_trading_date()` collapses that window back
onto D.

Every entry point takes an explicit `exchange` (no default, no inference
from the ticker) -- see EXCHANGES below for the supported set and their
timezone/session hours. Making exchange required here, rather than letting
it default to NSE, is deliberate: a caller that forgets to pass it fails
loudly instead of silently mislabeling a NYSE/NASDAQ config's dates with
NSE/IST hours (the original bug, task:d4c0016b).

The pre-open "yesterday" fallback below is itself weekend/holiday aware --
it walks back to the most recent actual trading day rather than blindly
subtracting one calendar day, so a Monday-morning pre-open run resolves
back to the prior Friday (or further, across a holiday), not to Sunday.
The walk-back is exchange-aware (task:aefb439b): it checks the target
exchange's own holiday calendar via `trading_calendar.should_skip(d,
exchange=...)`, not always NSE's. The skill's separate skip-and-report
check (`trading_calendar.should_skip()`) still governs whether a run
proceeds at all *today*; this module only resolves which trading day's
data a fetch actually sees once a run does proceed.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from stock_tracker.utils.trading_calendar import should_skip

IST = ZoneInfo("Asia/Kolkata")
EASTERN = ZoneInfo("America/New_York")

# exchange -> (timezone, session open, session close). NASDAQ shares NYSE's
# hours/timezone -- both are US equity markets on the same session clock.
EXCHANGES = {
    "NSE": {"tz": IST, "open": time(9, 15), "close": time(15, 30)},
    "NYSE": {"tz": EASTERN, "open": time(9, 30), "close": time(16, 0)},
    "NASDAQ": {"tz": EASTERN, "open": time(9, 30), "close": time(16, 0)},
}


def _exchange_config(exchange: str) -> dict:
    try:
        return EXCHANGES[exchange]
    except KeyError:
        raise ValueError(f"unknown exchange {exchange!r} -- expected one of {sorted(EXCHANGES)}")


def market_close(exchange: str) -> time:
    """The given exchange's daily session-close time, in its own timezone."""
    return _exchange_config(exchange)["close"]


def last_trading_day_on_or_before(d: date, exchange: str = "NSE") -> date:
    """Walk back from `d` (inclusive) to the nearest actual trading day.

    `exchange` selects which holiday calendar governs the walk-back
    (default "NSE" for existing NSE-only callers) -- see
    trading_calendar.EXCHANGE_HOLIDAYS for the supported set.
    """
    cur = d
    while should_skip(cur, exchange=exchange)[0]:
        cur -= timedelta(days=1)
    return cur


def _previous_trading_day(d: date, exchange: str = "NSE") -> date:
    """Walk back from `d` (exclusive) to the most recent actual trading day."""
    return last_trading_day_on_or_before(d - timedelta(days=1), exchange=exchange)


def effective_trading_datetime(now: datetime | None = None, *, exchange: str) -> datetime:
    """Return the (date, time) whose data a fetch at `now` actually sees, for `exchange`.

    Three cases, collapsed into one aware datetime in the exchange's own
    timezone:
    - before today's open: yesterday @ market close -- last available
      session hasn't changed since it closed
    - during today's session (open <= now < close): today @ `now`'s own
      time -- live, still moving
    - after today's close: today @ market close -- today's session is
      done and won't change again until tomorrow

    A checkpoint/price/etc. row timestamped >= this value is already
    current; no fetch can produce anything newer until the next session.

    now: naive or aware datetime; if aware, converted to the exchange's
    timezone; if naive, assumed to already be in that timezone (default:
    current time in that timezone).
    exchange: required, one of EXCHANGES's keys -- see module docstring
    for why this has no default.
    """
    cfg = _exchange_config(exchange)
    tz, market_open, close = cfg["tz"], cfg["open"], cfg["close"]

    if now is None:
        now = datetime.now(tz)
    elif now.tzinfo is not None:
        now = now.astimezone(tz)
    else:
        now = now.replace(tzinfo=tz)

    today = now.date()
    t = now.time()

    if should_skip(today, exchange=exchange)[0]:
        # Today isn't a trading day at all (weekend/holiday) -- the
        # open/close-time logic below only makes sense on an actual
        # trading day, so collapse straight to the last real session's
        # close regardless of what time it is right now.
        return datetime.combine(_previous_trading_day(today, exchange=exchange), close, tzinfo=tz)

    if t < market_open:
        return datetime.combine(_previous_trading_day(today, exchange=exchange), close, tzinfo=tz)
    if t < close:
        return now
    return datetime.combine(today, close, tzinfo=tz)


def effective_trading_date(now: datetime | None = None, *, exchange: str) -> date:
    """Return just the trading day from `effective_trading_datetime()` -- see there for the full rule."""
    return effective_trading_datetime(now, exchange=exchange).date()


def week_is_complete(week_end: date, now: datetime | None = None, *, exchange: str) -> bool:
    """Whether the trading week labelled `week_end` (a W-FRI resample label)
    has no session left to print, as of `now` on `exchange`.

    Judged from the calendar, not from which weekday the last bar fell on:
    a week whose Friday is a holiday is complete once Thursday closes, and a
    Friday whose session is still open is not complete yet (task:dabdc9bc).
    """
    eff = effective_trading_datetime(now, exchange=exchange)
    last_session = last_trading_day_on_or_before(week_end, exchange=exchange)
    if last_session < eff.date():
        return True
    return last_session == eff.date() and eff.time() >= market_close(exchange)


if __name__ == "__main__":
    print(effective_trading_datetime(exchange="NSE"))
