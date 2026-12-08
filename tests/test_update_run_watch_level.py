"""
Regression coverage for the watch_level breach check in compute_weekly_signal()
/ diff_and_flag(), rewritten by the 2026-10-05 trigger audit.

Two defects are pinned here, both found live on thangamayl (four consecutive
weekly closes below the level, every one dismissed) and hdfcbank:

1. Volume must NOT gate the breach. The old check only ALERTed on a sub-level
   weekly close when weekly volume also beat 2x the 20-week average -- a
   1-9%-of-weeks event on these names. A markdown out of distribution runs on
   CONTRACTING volume (supply absorbed, no bid left to generate turnover), so
   the gate suppressed the flag precisely when the thesis was most correct.

2. The check must be stateful. With no count of consecutive sub-level weeks,
   every run re-reported an ongoing breach as a fresh "first warning".

Also covers the scope fix: the check used to be `thesis_mode ==
"distribution_watch"` only, so accumulation_watch configs carrying a fixed
watch_level (hdfcbank, lululemon, tmpv, fico) got no level check at all.
"""

from datetime import datetime, time

import numpy as np
import pandas as pd
import pytest

from stock_tracker.utils.update_run import compute_weekly_signal, diff_and_flag

WATCH = 100.0


def _daily(closes_by_week, volume_per_day=1000.0, start="2025-01-06"):
    """Build a daily OHLCV frame from a list of per-week closes, ending on a
    Friday so every week in it counts as completed. `start` must be a Monday inside a year trading_calendar
    has holiday lists for (week_is_complete consults them)."""
    rows, idx = [], []
    start = pd.Timestamp(start)
    for w, close in enumerate(closes_by_week):
        for d in range(5):
            idx.append(start + pd.Timedelta(weeks=w, days=d))
            rows.append({"Close": close, "Volume": volume_per_day})
    return pd.DataFrame(rows, index=pd.DatetimeIndex(idx))


def _flags(df, watch_level=WATCH, thesis_mode="distribution_watch", now=None):
    weekly = compute_weekly_signal(df, watch_level, exchange="NSE", now=now)
    res = diff_and_flag(
        thesis_mode=thesis_mode,
        watch_level=watch_level,
        price={"close": float(df["Close"].iloc[-1])},
        weekly_close=weekly.get("weekly_close"),
        weekly_volume=weekly.get("weekly_volume"),
        weekly_avg_volume_20w=weekly.get("weekly_avg_volume_20w"),
        weeks_below_watch=weekly.get("weeks_below_watch"),
    )
    return weekly, [f for f in res["flags"] if "watch_level" in f["reason"]]


def test_counts_consecutive_weeks_below_level():
    df = _daily([110.0] * 25 + [95.0, 94.0, 93.0])
    weekly, _ = _flags(df)
    assert weekly["weeks_below_watch"] == 3


def test_count_resets_on_a_reclaim():
    df = _daily([110.0] * 25 + [95.0, 94.0, 101.0, 93.0])
    weekly, _ = _flags(df)
    assert weekly["weeks_below_watch"] == 1


def test_no_watch_level_means_no_count():
    weekly = compute_weekly_signal(_daily([110.0] * 28), exchange="NSE")
    assert "weeks_below_watch" not in weekly


def test_second_consecutive_close_alerts_on_contracting_volume():
    """The thangamayil case: the breach is real and the collapsing volume is
    the confirmation, not a reason to veto it."""
    df = _daily([110.0] * 25 + [95.0, 94.0])
    # Second breach week on a fraction of the 20-week average volume.
    df.loc[df.index[-5:], "Volume"] = 200.0
    weekly, flags = _flags(df)
    assert weekly["weekly_volume"] < weekly["weekly_avg_volume_20w"]
    assert [f["level"] for f in flags] == ["ALERT"]
    assert "2 consecutive weekly closes" in flags[0]["reason"]
    assert "contracting" in flags[0]["reason"]


def test_first_close_below_is_a_watch_not_an_alert():
    df = _daily([110.0] * 25 + [95.0])
    _, flags = _flags(df)
    assert [f["level"] for f in flags] == ["WATCH"]
    assert "a second consecutive one confirms" in flags[0]["reason"]


def test_volume_is_evidence_not_a_gate():
    """Same two-week price breach, opposite volume. Both ALERT; only the
    characterisation of the break differs."""
    quiet = _daily([110.0] * 25 + [95.0, 94.0])
    quiet.loc[quiet.index[-5:], "Volume"] = 200.0
    loud = _daily([110.0] * 25 + [95.0, 94.0])
    loud.loc[loud.index[-5:], "Volume"] = 5000.0

    _, quiet_flags = _flags(quiet)
    _, loud_flags = _flags(loud)
    assert quiet_flags[0]["level"] == loud_flags[0]["level"] == "ALERT"
    assert "contracting" in quiet_flags[0]["reason"]
    assert "expanding" in loud_flags[0]["reason"]


def test_accumulation_watch_configs_get_the_check_too():
    df = _daily([110.0] * 25 + [95.0, 94.0])
    _, flags = _flags(df, thesis_mode="accumulation_watch")
    assert [f["level"] for f in flags] == ["ALERT"]


def test_in_progress_week_is_excluded_from_the_count():
    """A mid-week run must not count the partial week, in either direction."""
    df = _daily([110.0] * 25 + [95.0, 94.0])
    # Append a Mon-Wed stub above the level: the completed count is unchanged.
    stub_idx = [df.index[-1] + pd.Timedelta(days=d) for d in (3, 4, 5)]
    stub = pd.DataFrame(
        {"Close": [120.0] * 3, "Volume": [1000.0] * 3}, index=pd.DatetimeIndex(stub_idx)
    )
    # Pin the clock inside the stub week -- a real clock would see 2025 as long done.
    now = datetime.combine(stub_idx[-1].date(), time(12, 0))
    weekly, flags = _flags(pd.concat([df, stub]), now=now)
    assert weekly["weeks_below_watch"] == 2
    assert flags[0]["level"] == "ALERT"


def test_insufficient_history_returns_empty():
    assert compute_weekly_signal(_daily([110.0] * 10), WATCH, exchange="NSE") == {}


def test_nan_close_breaks_the_run_rather_than_counting():
    df = _daily([110.0] * 25 + [95.0, np.nan, 93.0])
    weekly, _ = _flags(df)
    assert weekly["weeks_below_watch"] == 1


def test_friday_holiday_week_counts_once_thursday_closes():
    """NSE 2026-10-02 (Gandhi Jayanti) is a Friday holiday: the week's last
    bar is Thursday, and the week is complete -- not one week stale."""
    # 27 weeks ending the week of Mon 2026-09-28; drop the holiday Friday bar.
    df = _daily([110.0] * 25 + [95.0, 94.0], start="2026-03-30").iloc[:-1]
    assert df.index[-1] == pd.Timestamp("2026-10-01")
    weekly, flags = _flags(df, now=datetime(2026, 10, 2, 12, 0))
    assert weekly["weeks_below_watch"] == 2
    assert weekly["weekly_close"] == 94.0
    assert [f["level"] for f in flags] == ["ALERT"]


def test_friday_intraday_partial_bar_is_excluded_until_close():
    df = _daily([110.0] * 25 + [95.0, 94.0, 93.0])
    friday = df.index[-1].date()
    intraday, _ = _flags(df, now=datetime.combine(friday, time(12, 0)))
    assert intraday["weeks_below_watch"] == 2
    assert intraday["weekly_close"] == 94.0
    closed, _ = _flags(df, now=datetime.combine(friday, time(16, 0)))
    assert closed["weeks_below_watch"] == 3
