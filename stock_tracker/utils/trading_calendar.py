"""NSE equity-segment trading-day check (skill Step 0's skip-on-weekend/holiday rule).

Replaces prose in SKILL.md that told the LLM to manually compare today's
date against a hardcoded holiday list every run. `should_skip(d)` is the
single call site for that decision now; the list only needs updating here
each year, not re-verified against the skill's prose copy.
"""
from calendar import monthrange
from datetime import date, timedelta

# Source: https://www.nseindia.in/api/holiday-master?type=trading -- NSE's
# own live holiday-master API, the `CM` (equity Capital Market) segment
# specifically (the JSON also carries FO/CD/MF/etc segments with slightly
# different lists -- don't mix them up). Fetch it via Safari (plain
# requests.get() gets Akamai-blocked, see docs/nse_navigation.md), not
# copy-pasted from a circular PDF. Re-verify/replace at the start of each
# calendar year -- see YEAR below and the staleness check in should_skip().
#
# YEAR is the *current* calendar year these lists are maintained for. Past
# years are also supported as long as their list is present below (needed
# for historical backtests that walk trading days across a year boundary); a *future* year still raises, since pretending "no holidays" for an unknown year is the failure mode
# the staleness check exists to prevent.
YEAR = 2027

# NSE CM-segment trading holidays for 2025. Source: NSE's own 2025 holiday
# circular / holiday-master API (CM segment). Diwali Laxmi Pujan (2025-10-21)
# had only a Muhurat session -- the normal session was closed, so it counts
# as a holiday here.
NSE_HOLIDAYS_2025 = {
    date(2025, 2, 26): "Mahashivratri",
    date(2025, 3, 14): "Holi",
    date(2025, 3, 31): "Id-Ul-Fitr (Ramzan Id)",
    date(2025, 4, 10): "Shri Mahavir Jayanti",
    date(2025, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2025, 4, 18): "Good Friday",
    date(2025, 5, 1): "Maharashtra Day",
    date(2025, 8, 15): "Independence Day",
    date(2025, 8, 27): "Ganesh Chaturthi",
    date(2025, 10, 2): "Mahatma Gandhi Jayanti / Dussehra",
    date(2025, 10, 21): "Diwali Laxmi Pujan (normal session closed)",
    date(2025, 10, 22): "Diwali-Balipratipada",
    date(2025, 11, 5): "Prakash Gurpurb Sri Guru Nanak Dev",
    date(2025, 12, 25): "Christmas",
}

# NYSE/NASDAQ holidays for 2025. Source: NYSE published 2025 calendar. Note
# 2025-01-09 -- markets closed for the National Day of Mourning for former
# President Jimmy Carter (a one-off, not a recurring holiday).
NYSE_HOLIDAYS_2025 = {
    date(2025, 1, 1): "New Year's Day",
    date(2025, 1, 9): "National Day of Mourning (President Carter)",
    date(2025, 1, 20): "Martin Luther King Jr. Day",
    date(2025, 2, 17): "Washington's Birthday",
    date(2025, 4, 18): "Good Friday",
    date(2025, 5, 26): "Memorial Day",
    date(2025, 6, 19): "Juneteenth National Independence Day",
    date(2025, 7, 4): "Independence Day",
    date(2025, 9, 1): "Labor Day",
    date(2025, 11, 27): "Thanksgiving Day",
    date(2025, 12, 25): "Christmas Day",
}

NSE_HOLIDAYS_2026 = {
    date(2026, 1, 15): "Municipal Corporation Elections, Maharashtra",
    date(2026, 1, 26): "Republic Day",
    date(2026, 3, 3): "Holi",
    date(2026, 3, 26): "Ram Navami",
    date(2026, 3, 31): "Mahavir Jayanti",
    date(2026, 4, 3): "Good Friday",
    date(2026, 4, 14): "Ambedkar Jayanti",
    date(2026, 5, 1): "Maharashtra Day",
    date(2026, 5, 28): "Bakri Eid",
    date(2026, 6, 26): "Muharram",
    date(2026, 9, 14): "Ganesh Chaturthi",
    date(2026, 10, 2): "Gandhi Jayanti",
    date(2026, 10, 20): "Dussehra",
    date(2026, 11, 10): "Diwali-Balipratipada",
    date(2026, 11, 24): "Guru Nanak Jayanti",
    date(2026, 12, 25): "Christmas",
}
# Note: Diwali Laxmi Pujan (2026-11-08, a Sunday) is a Muhurat Trading
# session, not a regular holiday -- already excluded by the weekend check.

# Source: NYSE Group's published 2026 holiday calendar (ICE press release,
# cross-checked against tradinghours.com). NASDAQ shares this calendar --
# both are US equity markets on the same session clock (see trading_date.py).
# Re-verify/replace at the start of each calendar year, same as NSE's list.
NYSE_HOLIDAYS_2026 = {
    date(2026, 1, 1): "New Year's Day",
    date(2026, 1, 19): "Martin Luther King Jr. Day",
    date(2026, 2, 16): "Washington's Birthday",
    date(2026, 4, 3): "Good Friday",
    date(2026, 5, 25): "Memorial Day",
    date(2026, 6, 19): "Juneteenth National Independence Day",
    date(2026, 7, 3): "Independence Day (observed)",
    date(2026, 9, 7): "Labor Day",
    date(2026, 11, 26): "Thanksgiving Day",
    date(2026, 12, 25): "Christmas Day",
}

# NSE CM-segment trading holidays for 2027. Source: NSE circular NSE/CMTR/78111
# (2026-12-22), weekday entries only; its weekend list is left to the weekday check.
# Recheck against the holiday-master API, which still served 2026 on 2026-12-26.
NSE_HOLIDAYS_2027 = {
    date(2027, 1, 26): "Republic Day",
    date(2027, 3, 10): "Id-Ul-Fitr (Ramadan Eid)",
    date(2027, 3, 22): "Holi",
    date(2027, 3, 26): "Good Friday",
    date(2027, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2027, 4, 15): "Shri Ram Navami",
    date(2027, 4, 19): "Shri Mahavir Jayanti",
    date(2027, 5, 17): "Bakri Id",
    date(2027, 6, 16): "Muharram",
    date(2027, 10, 29): "Diwali Laxmi Pujan (Muhurat session only)",
}

# NYSE/NASDAQ holidays for 2027. Source: nyse.com/markets/hours-calendars, read 2026-12-26.
NYSE_HOLIDAYS_2027 = {
    date(2027, 1, 1): "New Year's Day",
    date(2027, 1, 18): "Martin Luther King Jr. Day",
    date(2027, 2, 15): "Washington's Birthday",
    date(2027, 3, 26): "Good Friday",
    date(2027, 5, 31): "Memorial Day",
    date(2027, 6, 18): "Juneteenth National Independence Day (observed)",
    date(2027, 7, 5): "Independence Day (observed)",
    date(2027, 9, 6): "Labor Day",
    date(2027, 11, 25): "Thanksgiving Day",
    date(2027, 12, 24): "Christmas Day (observed)",
}

# exchange -> {year: that exchange's holiday dict for that year}. NASDAQ
# shares NYSE's holiday calendar, same as it shares NYSE's timezone/session
# hours in trading_date.py. Every year present here is a supported lookup
# year in should_skip(); a year absent (and < YEAR) raises rather than being
# treated as holiday-free.
EXCHANGE_HOLIDAYS = {
    "NSE": {2025: NSE_HOLIDAYS_2025, 2026: NSE_HOLIDAYS_2026, 2027: NSE_HOLIDAYS_2027},
    "NYSE": {2025: NYSE_HOLIDAYS_2025, 2026: NYSE_HOLIDAYS_2026, 2027: NYSE_HOLIDAYS_2027},
    "NASDAQ": {2025: NYSE_HOLIDAYS_2025, 2026: NYSE_HOLIDAYS_2026, 2027: NYSE_HOLIDAYS_2027},
}


def should_skip(d: date | None = None, exchange: str = "NSE") -> tuple[bool, str]:
    """Return (skip, reason). reason is "" when skip is False.

    `exchange` selects which holiday calendar to check (default "NSE" for
    existing NSE-only callers) -- see EXCHANGE_HOLIDAYS for the supported
    set. Raises ValueError for an unknown exchange, for any year after
    YEAR (a stale list must not silently be treated as "no holidays"), or
    for a year before YEAR that has no list in EXCHANGE_HOLIDAYS -- add
    the historical list rather than let it pass holiday-free.
    """
    d = d or date.today()
    try:
        by_year = EXCHANGE_HOLIDAYS[exchange]
    except KeyError:
        raise ValueError(f"unknown exchange {exchange!r} -- expected one of {sorted(EXCHANGE_HOLIDAYS)}")
    if d.year > YEAR:
        raise ValueError(
            f"{exchange}_HOLIDAYS is stale for {d.year} (maintained through {YEAR}) -- "
            f"refresh the lists in trading_calendar.py before proceeding."
        )
    try:
        holidays = by_year[d.year]
    except KeyError:
        raise ValueError(
            f"no {exchange} holiday list for {d.year} -- add {exchange}_HOLIDAYS_{d.year} "
            f"to trading_calendar.py before checking historical dates."
        )
    if d.weekday() >= 5:
        return True, f"{d.isoformat()} is a weekend"
    if d in holidays:
        return True, f"{d.isoformat()} is a {exchange} holiday ({holidays[d]})"
    return False, ""



# NSE/BSE weekly F&O index-expiry days, per SEBI's 2025 single-weekly-expiry
# consolidation: Nifty (NSE benchmark) expires Tuesday, Sensex (BSE
# benchmark) expires Thursday. Re-verify against NSE/BSE circulars if this
# changes -- expiry-day assignment has moved before (pre-2025: Thursday for
# both NSE and BSE) and can move again.
EXPIRY_WEEKDAYS = {1: "Nifty (NSE)", 3: "Sensex (BSE)"}  # Mon=0 .. Sun=6


def is_expiry_day(d: date | None = None) -> dict:
    """Return expiry-day context for `d` (default today).

    {"is_expiry": bool, "index": str | None, "is_monthly": bool}

    An expiry that falls on an NSE holiday moves to the previous trading
    day (NSE/BSE circular rule), so `d` is an expiry when its nominal
    expiry weekday is `d` itself or lies in the run of non-trading days
    straight after it -- e.g. Tue 2026-11-10 (Diwali-Balipratipada) moves
    the Nifty expiry to Mon 2026-11-09, and a holiday `d` is never an
    expiry. The NSE list is used for both exchanges (BSE's matches it for
    trading holidays).

    `is_monthly` is True when the nominal expiry date is also the *last*
    occurrence of its weekday in the month (the monthly expiry, not just a
    weekly one) -- a shifted monthly expiry stays monthly. Monthly expiry
    sessions see the largest volume/delivery-%% distortion from
    derivatives unwind/rollover, but any weekly expiry can distort them
    too, just less so. Both cases should be treated as a caveat on that
    day's volume/delivery reading (see stock-tracker skill Step 2b), not
    as a reason to skip fetching -- equities still trade normally on
    expiry days, only the interpretation of volume/delivery needs the
    caveat.
    """
    d = d or date.today()
    none = {"is_expiry": False, "index": None, "is_monthly": False}
    try:
        if should_skip(d)[0]:
            return none
    except ValueError:
        pass  # no holiday list for d's year: fall back to the weekday rule

    # d itself, then each non-trading day after it up to the next session.
    candidates = [d]
    nxt = d + timedelta(days=1)
    while True:
        try:
            closed = should_skip(nxt)[0]
        except ValueError:
            break  # unknown year ahead: can't tell, assume no shift into it
        if not closed:
            break
        candidates.append(nxt)
        nxt += timedelta(days=1)

    indices, is_monthly = [], False
    for n in candidates:
        if n.weekday() in EXPIRY_WEEKDAYS:
            indices.append(EXPIRY_WEEKDAYS[n.weekday()])
            # no same-weekday date later this month
            is_monthly |= n.day + 7 > monthrange(n.year, n.month)[1]
    if not indices:
        return none
    return {"is_expiry": True, "index": " + ".join(indices), "is_monthly": is_monthly}


if __name__ == "__main__":
    print(should_skip())
    print(is_expiry_day())
