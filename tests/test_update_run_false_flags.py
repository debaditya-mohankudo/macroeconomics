"""Two flags that fired with nothing behind them (ltts, 2026-12-02)."""

import sqlite3

import pandas as pd
import pytest

from stock_tracker.utils.update_run import _event_notes, diff_and_flag, update_fib


def _reasons(**kwargs):
    return [f["reason"] for f in diff_and_flag(**kwargs)["flags"]]


def test_empty_event_notes_are_not_a_key_event():
    wyckoff = {"result": {"phase": "Distribution-C", "notes": _event_notes({})}}
    assert not _reasons(wyckoff=wyckoff, thesis_mode="accumulation_watch")


@pytest.mark.parametrize("notes", [
    "Spring 2026-03-13 price=2961.69",
    "SOS 2026-05-01 close=100.00",
    "2 LPS detected; SOS 2026-05-01 close=100.00",
])
def test_real_event_still_alerts(notes):
    wyckoff = {"result": {"phase": "Accumulation-D", "notes": notes}}
    reasons = _reasons(wyckoff=wyckoff, thesis_mode="accumulation_watch")
    assert any("key event" in r for r in reasons)


@pytest.mark.parametrize("prior, reset", [
    (None, False),
    ({"swing_high": 120.0, "swing_low": 80.0, "distance_pct": 30.0}, False),
    ({"swing_high": 130.0, "swing_low": 80.0, "distance_pct": 30.0}, True),
])
def test_swing_reset_only_when_a_swing_level_moves(prior, reset):
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE fib_levels (date, swing_high, swing_low, swing_high_date, swing_low_date,"
        " direction, level_236, level_382, level_500, level_618, level_786,"
        " nearest_level, nearest_level_price, distance_pct, notes)"
    )
    df = pd.DataFrame(
        {"High": [120.0, 110.0], "Low": [100.0, 80.0]},
        index=pd.to_datetime(["2026-01-01", "2026-02-02"]),
    )
    quote = {"date": "2026-03-03", "close": 100.0, "high": 101.0, "low": 99.0}
    fib = update_fib(db, df, quote, prior, "NSE", True)

    # The distance moved in every prior-row case, so a row is written either way.
    assert fib["written"]
    assert any("Swing" in r for r in _reasons(fib=fib)) is reset
