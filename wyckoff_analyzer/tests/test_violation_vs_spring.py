"""
Boundary tests for the spring / structure-violation split (task b3ed604b).

A break below the SC low is a spring while it is both shallow enough
(SPRING_MAX_BREAK) and recent enough (SPRING_RECOVER_BARS) to still qualify as one.
Past either bound the structure is violated. These build synthetic frames so the
boundary is tested directly rather than through whatever the fixture happens to do.
"""

import pandas as pd
import pytest

import wyckoff_accumulation_analyzer as W

SC_LOW = 100.0


def _frame(closes) -> pd.DataFrame:
    """Minimal frame carrying just what classify_phase reads."""
    idx = pd.date_range("2026-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"Close": [float(c) for c in closes]}, index=idx)


def _events(**over) -> dict:
    ev = {"sc": {"price_low": SC_LOW, "idx": 0}, "ar": None, "sts": [],
          "spring": None, "sos": None, "lps": [], "buec": None}
    ev.update(over)
    return ev


def _classify(closes, **over):
    return W.classify_phase(_events(**over), _frame(closes))


# ══════════════════════════════════════════════════════════════
# Shallow + recent → possible spring
# ══════════════════════════════════════════════════════════════
def test_shallow_recent_break_is_possible_spring():
    letter, desc, conf = _classify([105, 103, 99.9])
    assert letter == "C?"
    assert conf == 40
    assert "Possible Spring" in desc


def test_the_original_whipsaw_bar():
    """0.10% breach — the 2026-06-29 case that used to read 'invalidated'."""
    letter, _, _ = _classify([105, 103, SC_LOW * 0.999])
    assert letter == "C?"


def test_break_at_exactly_max_depth_is_still_a_spring():
    letter, _, _ = _classify([105, SC_LOW * (1 - W.SPRING_MAX_BREAK)])
    assert letter == "C?"


def test_break_at_exactly_max_duration_is_still_a_spring():
    closes = [105] + [99.5] * W.SPRING_RECOVER_BARS
    assert _classify(closes)[0] == "C?"


# ══════════════════════════════════════════════════════════════
# Too deep or too long → violation
# ══════════════════════════════════════════════════════════════
def test_break_deeper_than_max_is_a_violation():
    letter, desc, conf = _classify([105, SC_LOW * (1 - W.SPRING_MAX_BREAK) - 0.01])
    assert letter == "!"
    assert conf == 0
    assert "Structure Violated" in desc


def test_break_longer_than_recovery_window_is_a_violation():
    closes = [105] + [99.5] * (W.SPRING_RECOVER_BARS + 1)
    assert _classify(closes)[0] == "!"


def test_unrecovered_bars_counted_consecutively_from_the_end():
    """
    An old break that recovered must not count toward the current one — only the
    unbroken run of sub-SC closes at the tail matters.
    """
    closes = [99] * 10 + [105] + [99.5] * 2
    assert _classify(closes)[0] == "C?"


# ══════════════════════════════════════════════════════════════
# No break → normal classification resumes
# ══════════════════════════════════════════════════════════════
def test_close_above_sc_low_is_not_flagged():
    assert _classify([95, 99, SC_LOW + 0.01])[0] != "C?"


def test_intraday_wick_below_support_is_not_a_violation():
    """
    The violation check reads CLOSE, not LOW — a wick that pierces support and
    closes back above is a spring, which is the whole point of the price-basis split.
    """
    df = _frame([105, 103, SC_LOW + 1.0])
    df["Low"] = [104.0, 102.0, SC_LOW - 5.0]
    assert W.classify_phase(_events(), df)[0] != "!"


def test_no_sc_means_no_verdict():
    assert W.classify_phase(_events(sc=None), _frame([50, 40]))[0] == "?"


@pytest.mark.parametrize("phase_letter", ["C?", "!"])
def test_states_are_reachable_and_distinct(phase_letter):
    shallow = _classify([105, 99.9])[0]
    deep = _classify([105, 50.0])[0]
    assert {shallow, deep} == {"C?", "!"}
    assert phase_letter in {shallow, deep}
