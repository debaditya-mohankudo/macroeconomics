"""
Regression tests for logic-review Findings 2 and 3 (task:739f8ed1).

Finding 2: accumulation_score() never consulted classify_phase's structure-
violation state, so a report could show "STRUCTURE VIOLATED" next to a high
"Accumulation Score". Fixed by threading `phase_letter` through and zeroing
the score (mirroring classify_phase's own confidence=0 for "!").

Finding 3: detect_prior_downtrend()'s `decline > 15 or slope < 0` gate let a
barely-negative regression slope alone award the downtrend point, even with
a peak-to-trough decline well under 15%. Fixed with a secondary decline
floor (DOWNTREND_SLOPE_MIN_DECLINE) that the slope-only path must still clear.
"""

import numpy as np
import pandas as pd
import pytest

import wyckoff_accumulation_analyzer as W


# ── Finding 2: accumulation_score() zeroes on structure violation ──────────

def _events_with_full_structure():
    """Every event present so the un-violated score would be high."""
    return {
        "sc": {"vol_ratio": 3.0}, "ar": {"idx": 1}, "sts": [{}, {}, {}],
        "spring": {"idx": 2}, "sos": {"idx": 3}, "lps": [{}], "buec": {"idx": 4},
    }


def test_score_is_high_when_not_violated():
    res = W.accumulation_score(_events_with_full_structure(), {"vol_contraction": True},
                                has_downtrend=True, phase_letter="D")
    assert res["total"] >= 75
    assert "Violated" not in res["label"]


def test_score_zeroed_when_structure_violated():
    res = W.accumulation_score(_events_with_full_structure(), {"vol_contraction": True},
                                has_downtrend=True, phase_letter="!")
    assert res["total"] == 0
    assert "Violated" in res["label"]
    # the historical tally is still itemized, just offset to zero
    assert res["breakdown"]["Structure Violated (score zeroed)"] < 0


def test_score_unaffected_when_phase_letter_omitted():
    """Default (no phase_letter passed) must behave exactly as before this fix."""
    res = W.accumulation_score(_events_with_full_structure(), {"vol_contraction": True},
                                has_downtrend=True)
    assert res["total"] >= 75
    assert "Violated" not in res["label"]


# ── Finding 3: prior-downtrend gate needs a real decline, not just slope sign ─

def _frame_from_closes(closes) -> pd.DataFrame:
    idx = pd.date_range("2022-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({
        "High": closes, "Low": closes, "Close": closes,
    }, index=idx)


def test_barely_negative_slope_with_shallow_decline_is_not_a_downtrend():
    """Noisy near-flat action with a tiny negative drift and <8% peak-to-trough
    decline must NOT be flagged as a prior downtrend."""
    n = W.DOWNTREND_WINDOW
    rng = np.random.RandomState(0)
    # Flat baseline of 100 with small noise and a barely-negative drift --
    # keeps peak-to-trough decline well under DOWNTREND_SLOPE_MIN_DECLINE.
    closes = 100 - np.linspace(0, 0.5, n) + rng.uniform(-1.0, 1.0, n)
    df = _frame_from_closes(closes)
    has_dt, decline = W.detect_prior_downtrend(df, sc_idx=n)
    assert decline < W.DOWNTREND_SLOPE_MIN_DECLINE
    assert bool(has_dt) is False


def test_negative_slope_with_real_decline_is_still_a_downtrend():
    """A real, if under-15%, decline with a negative slope should still count --
    the fix narrows the gate, it doesn't remove the slope-only path entirely."""
    n = W.DOWNTREND_WINDOW
    closes = np.linspace(100, 88, n)  # 12% peak-to-trough, negative slope
    df = _frame_from_closes(closes)
    has_dt, decline = W.detect_prior_downtrend(df, sc_idx=n)
    assert decline > W.DOWNTREND_SLOPE_MIN_DECLINE
    assert decline < 15
    assert bool(has_dt) is True


def test_steep_decline_still_flags_downtrend_regardless_of_slope_gate():
    n = W.DOWNTREND_WINDOW
    closes = np.linspace(100, 70, n)  # 30% decline, well past the primary bar
    df = _frame_from_closes(closes)
    has_dt, decline = W.detect_prior_downtrend(df, sc_idx=n)
    assert decline > 15
    assert bool(has_dt) is True
