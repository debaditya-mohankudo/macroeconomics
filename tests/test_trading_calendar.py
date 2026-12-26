from datetime import date

import pytest

from stock_tracker.utils.trading_calendar import EXCHANGE_HOLIDAYS, YEAR, should_skip


def test_weekday_non_holiday_does_not_skip():
    # 2026-08-12 is a Wednesday, not in NSE_HOLIDAYS_2026.
    skip, reason = should_skip(date(2026, 8, 12))
    assert skip is False
    assert reason == ""


def test_saturday_skips_as_weekend():
    skip, reason = should_skip(date(2026, 8, 15))  # Saturday
    assert skip is True
    assert "weekend" in reason


def test_sunday_skips_as_weekend():
    skip, reason = should_skip(date(2026, 8, 16))  # Sunday
    assert skip is True
    assert "weekend" in reason


def test_known_holiday_skips_with_named_reason():
    skip, reason = should_skip(date(2026, 1, 26))  # Republic Day
    assert skip is True
    assert "Republic Day" in reason


def test_future_year_raises_instead_of_silently_passing():
    with pytest.raises(ValueError, match="stale"):
        should_skip(date(YEAR + 1, 1, 3))


def test_new_year_2027_is_a_session_on_nse_but_not_nyse():
    assert should_skip(date(2027, 1, 1)) == (False, "")
    assert should_skip(date(2027, 1, 1), exchange="NYSE")[0] is True


@pytest.mark.parametrize("exchange", sorted(EXCHANGE_HOLIDAYS))
def test_every_listed_holiday_is_a_weekday_of_its_own_year(exchange):
    # catches a mistyped date: the exchanges' own lists name the weekday
    for year, days in EXCHANGE_HOLIDAYS[exchange].items():
        assert all(d.year == year and d.weekday() < 5 for d in days), year


def test_past_year_with_a_list_is_supported():
    # 2025-03-14 is Holi (NSE 2025 list); 2025-03-12 is an ordinary Wednesday.
    skip, reason = should_skip(date(2025, 3, 14))
    assert skip is True
    assert "Holi" in reason

    skip, reason = should_skip(date(2025, 3, 12))
    assert skip is False
    assert reason == ""


def test_past_year_without_a_list_raises():
    with pytest.raises(ValueError, match="no NSE holiday list for 2024"):
        should_skip(date(2024, 6, 3))


def test_nyse_holiday_skips_on_a_normal_nse_trading_day():
    # 2026-07-03 (Independence Day observed) is a NYSE holiday but an
    # ordinary NSE trading day -- the whole point of this being exchange-aware.
    skip, reason = should_skip(date(2026, 7, 3), exchange="NYSE")
    assert skip is True
    assert "Independence Day" in reason

    nse_skip, _ = should_skip(date(2026, 7, 3), exchange="NSE")
    assert nse_skip is False


def test_nasdaq_shares_nyse_holiday_calendar():
    skip, reason = should_skip(date(2026, 7, 3), exchange="NASDAQ")
    assert skip is True
    assert "Independence Day" in reason


def test_unknown_exchange_raises():
    with pytest.raises(ValueError, match="unknown exchange"):
        should_skip(date(2026, 8, 12), exchange="BSE")


def test_no_arg_defaults_to_todays_date(monkeypatch):
    # Pin "today" to a known non-holiday weekday so this test doesn't
    # depend on the real calendar date it happens to run on.
    import stock_tracker.utils.trading_calendar as tc

    class FixedDate(date):
        @classmethod
        def today(cls):
            return date(2026, 8, 12)

    monkeypatch.setattr(tc, "date", FixedDate)
    skip, reason = should_skip()
    assert skip is False
    assert reason == ""


# --- is_expiry_day: holiday shift -------------------------------------------

from stock_tracker.utils.trading_calendar import is_expiry_day


def test_plain_tuesday_is_nifty_weekly_expiry():
    assert is_expiry_day(date(2026, 11, 3)) == {
        "is_expiry": True, "index": "Nifty (NSE)", "is_monthly": False}


def test_holiday_tuesday_moves_nifty_expiry_to_monday():
    # Tue 2026-11-10 is Diwali-Balipratipada.
    assert is_expiry_day(date(2026, 11, 10))["is_expiry"] is False
    assert is_expiry_day(date(2026, 11, 9)) == {
        "is_expiry": True, "index": "Nifty (NSE)", "is_monthly": False}


def test_dussehra_week_matches_bhavcopy_expiry():
    # Bhavcopy carried XpryDt 2026-10-19 (Mon) for the Dussehra (Tue 10-20) week.
    assert is_expiry_day(date(2026, 10, 19))["is_expiry"] is True
    assert is_expiry_day(date(2026, 10, 20))["is_expiry"] is False


def test_shifted_monthly_expiry_stays_monthly():
    # Tue 2026-11-24 (Guru Nanak Jayanti) is the last Tuesday of November.
    assert is_expiry_day(date(2026, 11, 23)) == {
        "is_expiry": True, "index": "Nifty (NSE)", "is_monthly": True}


def test_holiday_thursday_moves_sensex_expiry_to_wednesday():
    # Thu 2026-03-26 is Ram Navami.
    assert is_expiry_day(date(2026, 3, 25))["index"] == "Sensex (BSE)"
    assert is_expiry_day(date(2026, 3, 26))["is_expiry"] is False


def test_ordinary_monday_is_not_expiry():
    assert is_expiry_day(date(2026, 11, 2))["is_expiry"] is False


def test_year_end_does_not_raise_on_unknown_next_year():
    # The day after YEAR's last day has no holiday list.
    is_expiry_day(date(YEAR, 12, 31))
    # Thu 2026-12-31, across a year end that does have one.
    assert is_expiry_day(date(2026, 12, 31))["index"] == "Sensex (BSE)"
