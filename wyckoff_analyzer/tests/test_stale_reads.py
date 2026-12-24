"""
Reads that outlived the price action behind them (task:080aada9).

Three defects found by replaying the analyzer over 92 NSE stocks: distribution
calls never expired, failed breakouts stayed in Phase D, and an SOS fired before
its confirming bars existed.
"""

import pandas as pd
import pytest

import wyckoff_accumulation_analyzer as W

BC_HIGH = 100.0
AR_HIGH = 100.0


def _closes(closes) -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"Close": [float(c) for c in closes]}, index=idx)


def _dist(closes, **over):
    ev = {"bc": {"price_high": BC_HIGH, "vol_ratio": 3.0}, "ar": {"price_low": 80.0},
          "uts": [], "utad": None, "sow": None, "lpsy": None, **over}
    return ev, W.classify_dist_phase(ev, _closes(closes))


# ── Distribution expires above the BC high ────────────────────
@pytest.mark.parametrize("over", [{"sow": {"idx": 1}}, {"sow": {"idx": 1}, "lpsy": {"idx": 2}}])
def test_markdown_read_is_invalid_on_any_close_above_the_bc_high(over):
    _, (letter, desc, conf) = _dist([90, 75, 100.5], **over)
    assert (letter, conf) == ("!", 0)
    assert "Distribution Invalidated" in desc


def test_markdown_read_survives_below_the_bc_high():
    assert _dist([90, 75, 99.5], sow={"idx": 1}, lpsy={"idx": 2})[1][0] == "E"


def test_possible_upthrust_is_not_yet_an_invalidation():
    assert _dist([90] + [101] * W.SPRING_RECOVER_BARS)[1][0] == "A"


@pytest.mark.parametrize("closes", [
    [90] + [101] * (W.SPRING_RECOVER_BARS + 1),
    [90, BC_HIGH * (1 + W.SPRING_MAX_BREAK) + 0.1],
    [101] * (W.SPRING_RECOVER_BARS + 1),
])
def test_breakout_too_long_or_too_far_invalidates_before_a_sow(closes):
    assert _dist(closes)[1][0] == "!"


def test_invalidated_distribution_scores_zero():
    ev, (letter, _, _) = _dist([90, 75, 101], sow={"idx": 1})
    assert W.distribution_score(ev, True, letter)["total"] == 0
    assert W.distribution_score(ev, True)["total"] > 0


# ── SOS needs its confirming bars ─────────────────────────────
def _breakout(after) -> pd.DataFrame:
    closes = [95.0] * 3 + [105.0] + list(after)
    df = _closes(closes)
    df["High"], df["Volume"] = df["Close"] + 1, 1000
    df["is_bull"], df["vol_ratio"] = True, 1.0
    df["range"], df["range_avg"] = 2.0, 2.0
    df.iloc[3, df.columns.get_loc("vol_ratio")] = 3.0
    return df


def test_sos_waits_for_all_confirming_bars():
    n = W.SOS_CONFIRM_BARS
    assert W.detect_sos(_breakout([104] * (n - 1)), AR_HIGH, 0) is None
    assert W.detect_sos(_breakout([104] * n), AR_HIGH, 0)["idx"] == 3


# ── A failed breakout is not Phase D ──────────────────────────
@pytest.mark.parametrize("last, failed", [(96.0, True), (98.0, False), (104.0, False)])
def test_breakout_fails_only_below_the_backup_band(last, failed):
    assert W.breakout_failed(_closes([105, last]), AR_HIGH) is failed


@pytest.mark.parametrize("last, live", [(104.0, True), (90.0, False)])
def test_failed_breakout_leaves_phase_d_and_the_score(monkeypatch, last, live):
    df = _breakout([104] * 6 + [last])
    df["Low"], df["Open"] = df["Close"] - 1, df["Close"]
    sos = {"idx": 3, "date": df.index[3], "price_close": 105.0, "price_high": 106.0,
           "volume": 1000, "vol_ratio": 3.0, "breakout_pct": 5.0}
    monkeypatch.setattr(W, "detect_sc", lambda d: {
        "idx": 0, "date": df.index[0], "price_low": 80.0, "vol_ratio": 3.0})
    monkeypatch.setattr(W, "detect_bc", lambda d: None)
    monkeypatch.setattr(W, "detect_prior_downtrend", lambda *x: (True, 20.0))
    monkeypatch.setattr(W, "detect_ps", lambda *a: None)
    monkeypatch.setattr(W, "detect_ar", lambda *a: {"idx": 1, "price_high": AR_HIGH})
    monkeypatch.setattr(W, "detect_sts", lambda *a: [])
    monkeypatch.setattr(W, "detect_spring", lambda *a: None)
    monkeypatch.setattr(W, "detect_sos", lambda *a: dict(sos))
    monkeypatch.setattr(W, "analyze_phase_b", lambda *a: dict(W._PHASE_B_EMPTY))
    res = W.run_detectors(df)
    assert (res["phase_info"][0] in ("D", "E")) is live
    assert ("Sign of Strength" in res["score_info"]["breakdown"]) is live
    assert bool(res["events"].get("failed_sos")) is not live
    assert ("failed" in res["phase_info"][1]) is not live
