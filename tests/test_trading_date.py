from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from stock_tracker.utils.trading_date import (
    EASTERN,
    IST,
    effective_trading_date,
    effective_trading_datetime,
    last_trading_day_on_or_before,
)


def _ist(y, m, d, h, minute):
    return datetime(y, m, d, h, minute, tzinfo=IST)


def test_pre_open_resolves_to_prior_close():
    # 08:00 IST, before 09:15 open -- last available close is yesterday's.
    result = effective_trading_datetime(_ist(2026, 8, 12, 8, 0), exchange="NSE")
    assert result == _ist(2026, 8, 11, 15, 30)


def test_mid_session_returns_live_time():
    # 11:30 IST, market open -- data is live, as-of-now.
    now = _ist(2026, 8, 12, 11, 30)
    result = effective_trading_datetime(now, exchange="NSE")
    assert result == now


def test_after_close_pins_to_todays_close():
    # 18:00 IST, after 15:30 close -- today's session is done.
    result = effective_trading_datetime(_ist(2026, 8, 12, 18, 0), exchange="NSE")
    assert result == _ist(2026, 8, 12, 15, 30)


def test_exact_open_boundary_is_live():
    # 09:15:00 is the open instant itself -- treated as live, not pre-open.
    now = _ist(2026, 8, 12, 9, 15)
    result = effective_trading_datetime(now, exchange="NSE")
    assert result == now


def test_exact_close_boundary_pins_to_close():
    # 15:30:00 is the close instant itself -- treated as after-close.
    result = effective_trading_datetime(_ist(2026, 8, 12, 15, 30), exchange="NSE")
    assert result == _ist(2026, 8, 12, 15, 30)


def test_weekend_daytime_call_resolves_to_last_trading_days_close():
    # 2026-09-13 is a Sunday. 11:00 IST falls inside the normal
    # open<=t<close window, but today isn't a trading day at all -- must
    # not be treated as "live", must walk back to Friday's close.
    result = effective_trading_datetime(_ist(2026, 9, 13, 11, 0), exchange="NSE")
    assert result == _ist(2026, 9, 11, 15, 30)


def test_weekend_evening_call_resolves_to_last_trading_days_close():
    # Saturday evening, after what would be close time -- same bug window.
    result = effective_trading_datetime(_ist(2026, 9, 12, 20, 0), exchange="NSE")
    assert result == _ist(2026, 9, 11, 15, 30)


def test_weekend_pre_open_call_resolves_to_last_trading_days_close():
    # Saturday morning, before what would be open time.
    result = effective_trading_datetime(_ist(2026, 9, 12, 8, 0), exchange="NSE")
    assert result == _ist(2026, 9, 11, 15, 30)


def test_effective_trading_date_is_date_only_view():
    now = _ist(2026, 8, 12, 8, 0)
    assert effective_trading_date(now, exchange="NSE") == date(2026, 8, 11)
    assert effective_trading_date(now, exchange="NSE") == effective_trading_datetime(now, exchange="NSE").date()


def test_naive_datetime_assumed_ist():
    naive = datetime(2026, 8, 12, 8, 0)
    aware = _ist(2026, 8, 12, 8, 0)
    assert effective_trading_datetime(naive, exchange="NSE") == effective_trading_datetime(aware, exchange="NSE")


def test_other_timezone_converted_to_ist():
    # 2026-08-12 03:00 UTC == 2026-08-12 08:30 IST -- still pre-open.
    utc = datetime(2026, 8, 12, 3, 0, tzinfo=ZoneInfo("UTC"))
    result = effective_trading_datetime(utc, exchange="NSE")
    assert result == _ist(2026, 8, 11, 15, 30)


def _et(y, m, d, h, minute):
    return datetime(y, m, d, h, minute, tzinfo=EASTERN)


def test_nyse_pre_open_resolves_to_prior_close():
    # 08:55 ET, before 09:30 NYSE open -- last available close is yesterday's.
    result = effective_trading_datetime(_et(2026, 8, 26, 8, 55), exchange="NYSE")
    assert result == _et(2026, 8, 25, 16, 0)


def test_nyse_mid_session_returns_live_time():
    now = _et(2026, 8, 26, 11, 0)
    result = effective_trading_datetime(now, exchange="NYSE")
    assert result == now


def test_nyse_after_close_pins_to_todays_close():
    result = effective_trading_datetime(_et(2026, 8, 26, 18, 0), exchange="NYSE")
    assert result == _et(2026, 8, 26, 16, 0)


def test_nasdaq_shares_nyse_hours():
    now = _et(2026, 8, 26, 8, 55)
    assert effective_trading_datetime(now, exchange="NASDAQ") == effective_trading_datetime(now, exchange="NYSE")


def test_unknown_exchange_raises():
    with pytest.raises(ValueError):
        effective_trading_datetime(_ist(2026, 8, 12, 11, 0), exchange="BSE")


def test_exchange_is_required_keyword():
    with pytest.raises(TypeError):
        effective_trading_datetime(_ist(2026, 8, 12, 11, 0))  # missing required `exchange` kwarg


def test_last_trading_day_on_or_before_returns_itself_when_trading_day():
    # 2026-08-20 is a Thursday, not an NSE holiday.
    assert last_trading_day_on_or_before(date(2026, 8, 20)) == date(2026, 8, 20)


def test_last_trading_day_on_or_before_walks_back_over_weekend():
    # 2026-08-15 is a Saturday -- collapses back to Friday 2026-08-14.
    assert last_trading_day_on_or_before(date(2026, 8, 15)) == date(2026, 8, 14)


def test_last_trading_day_on_or_before_is_nse_only_by_default():
    # 2026-07-03 (Independence Day observed, a NYSE holiday) is an ordinary
    # NSE trading day -- the default "NSE" exchange must not skip it.
    assert last_trading_day_on_or_before(date(2026, 7, 3)) == date(2026, 7, 3)


def test_last_trading_day_on_or_before_walks_back_over_nyse_holiday():
    # 2026-07-03 (Friday, Independence Day observed) is a NYSE holiday;
    # 2026-07-04/05 are a weekend -- NYSE's last trading day is 2026-07-02.
    assert last_trading_day_on_or_before(date(2026, 7, 3), exchange="NYSE") == date(2026, 7, 2)


def test_nyse_pre_open_walks_back_over_us_holiday_not_nse_holiday():
    # The regression this task exists to fix: 08:00 ET on the Monday after
    # Independence Day (observed Fri 2026-07-03), pre-open. NYSE's last
    # close is Thursday 2026-07-02 (Fri/Sat/Sun all non-trading for NYSE).
    # Before this fix, effective_trading_datetime() didn't thread `exchange`
    # into its own walk-back, and NYSE's holiday wasn't even in the NSE-only
    # calendar it consulted.
    result = effective_trading_datetime(_et(2026, 7, 6, 8, 0), exchange="NYSE")
    assert result == _et(2026, 7, 2, 16, 0)
