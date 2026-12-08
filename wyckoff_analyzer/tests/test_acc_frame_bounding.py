"""
Accumulation-side bounding mirrors the distribution-side bounding (task TBD).

`run_detectors` already bounded the distribution chain (dist_frame) to
`df.iloc[:sc_idx]` when the BC precedes the SC, so detect_sow etc. cannot
reach into a newer accumulation structure -- pinned by
test_detectors.py::test_sow_does_not_cross_into_later_structure.

The reverse direction had no such bound: when the SC precedes the BC (the
stock accumulated, broke out, and only later started distributing), the
accumulation chain -- detect_ar / detect_sts / detect_spring / detect_sos /
detect_lps / detect_buec, and the tail(10) checks inside classify_phase --
ran against the full, unrestricted frame. A bar that belongs to the newer
distribution episode (including the BC's own high-volume bullish bar, or a
rally shortly after it) could therefore be picked up as a spring or an SOS
for the *old* accumulation structure, or tip classify_phase's Phase E check.

These tests build a minimal synthetic frame with `detect_sc`/`detect_bc`
monkeypatched to fixed anchors, and a single "trap" bar placed 20 bars after
the BC that has the classic shape of a spring (shallow low, quick recovery)
and of a sustained SOS breakout. Before bounding, `run_detectors` picks the
trap bar up as a Spring (`phase_info` == "Phase C — Spring / Shakeout
Detected"); after bounding it must not, because that bar belongs to the
newer, already-distributing structure.
"""

import numpy as np
import pandas as pd
import pytest

import wyckoff_accumulation_analyzer as W

SC_IDX, BC_IDX, AR_HIGH = 50, 300, 108.0
TRAP_IDX = SC_IDX + BC_IDX  # placeholder, overwritten below for clarity
TRAP_IDX = 320              # 20 bars after the BC


def _flat_frame(n: int = 400) -> pd.DataFrame:
    dates = pd.date_range("2022-01-01", periods=n, freq="B")
    close = np.full(n, 100.0)
    vol = np.full(n, 100_000.0)
    return pd.DataFrame(
        {"Open": close.copy(), "High": close.copy(), "Low": close.copy(),
         "Close": close.copy(), "Volume": vol},
        index=dates,
    )


@pytest.fixture
def bounding_frame() -> pd.DataFrame:
    """
    Flat at 100 everywhere except:
      * bar SC_IDX+1 -- a rally to AR_HIGH (108), giving detect_ar its AR
      * bar TRAP_IDX  -- a bar 20 bars *after* the BC anchor that looks like
        both a spring (low = 99, 1% below the SC low, recovers immediately)
        and the start of a sustained SOS breakout (closes at 128, far above
        AR_HIGH, on 50x volume, and holds for the next 5 bars)
    """
    df = _flat_frame()
    df.loc[df.index[SC_IDX + 1], ["Open", "High", "Low", "Close"]] = \
        [100, AR_HIGH, 100, AR_HIGH]

    i = TRAP_IDX
    df.loc[df.index[i], ["Open", "High", "Low", "Close", "Volume"]] = \
        [100, 130, 99, 128, 5_000_000]
    for j in range(i + 1, i + 6):
        df.loc[df.index[j], ["Open", "High", "Low", "Close", "Volume"]] = \
            [128, 129, 127, 128, 200_000]
    return df


@pytest.fixture
def fake_climaxes(bounding_frame, monkeypatch):
    """Pin SC/BC to fixed anchors so the test isolates the bounding logic
    from the (unrelated) climax-selection heuristics in detect_sc/detect_bc."""
    dfm = W.compute_metrics(bounding_frame)
    sc = {"idx": SC_IDX, "date": dfm.index[SC_IDX], "price_low": 100.0,
          "price_close": 100.0, "volume": 100_000, "vol_ratio": 3.0,
          "wick_r": 0.3, "score": 3.3}
    bc = {"idx": BC_IDX, "date": dfm.index[BC_IDX], "price_high": 100.0,
          "price_close": 100.0, "volume": 100_000, "vol_ratio": 3.0,
          "upper_wick_r": 0.3, "score": 3.3}
    monkeypatch.setattr(W, "detect_sc", lambda df: sc)
    monkeypatch.setattr(W, "detect_bc", lambda df: bc)
    return dfm


def test_trap_bar_after_bc_is_not_claimed_as_a_spring(fake_climaxes):
    res = W.run_detectors(fake_climaxes)
    assert res["events"]["spring"] is None, (
        "the post-BC trap bar was picked up as a Spring for the older "
        "accumulation structure -- it belongs to the newer distribution one"
    )


def test_trap_bar_after_bc_is_not_claimed_as_sos(fake_climaxes):
    res = W.run_detectors(fake_climaxes)
    assert res["events"]["sos"] is None


def test_phase_info_does_not_read_bars_past_the_newer_bc(fake_climaxes):
    """
    With the trap bar correctly excluded, nothing beyond a couple of
    Secondary Tests has happened yet in the (bounded) accumulation window,
    so the phase must be Phase A/B, never the false "Phase C — Spring" the
    unbounded chain used to report.
    """
    res = W.run_detectors(fake_climaxes)
    assert res["phase_info"][0] in ("A", "B")


def test_acc_frame_ends_at_bc_idx_when_bc_is_newer(fake_climaxes):
    """Unit check on the bound itself, independent of which detector trips on it."""
    sc = W.detect_sc(fake_climaxes)
    bc = W.detect_bc(fake_climaxes)
    assert bc["idx"] > sc["idx"]
    res = W.run_detectors(fake_climaxes)
    for key in ("ar", "spring", "sos"):
        ev = res["events"].get(key)
        if ev:
            assert ev["idx"] < bc["idx"], f"{key} at {ev['idx']} reaches past BC {bc['idx']}"
    for lp in res["events"].get("lps") or []:
        assert lp["idx"] < bc["idx"]


def test_bounding_only_engages_when_bc_is_actually_newer(monkeypatch):
    """
    Regression guard: the existing HAPPSTMNDS fixture has BC (idx 248) before
    SC (idx 430), so acc_frame must stay == df and every existing golden
    value in test_detectors.py/test_harness.py must be untouched by this
    change. This is a light unit-level echo of that -- when bc_idx < sc_idx,
    detect_ar/etc. must receive the same frame length as the input.
    """
    df = _flat_frame(200)
    df.loc[df.index[101], ["Open", "High", "Low", "Close"]] = [100, 108, 100, 108]
    dfm = W.compute_metrics(df)

    sc = {"idx": 100, "date": dfm.index[100], "price_low": 100.0,
          "price_close": 100.0, "volume": 100_000, "vol_ratio": 3.0,
          "wick_r": 0.3, "score": 3.3}
    bc = {"idx": 10, "date": dfm.index[10], "price_high": 100.0,
          "price_close": 100.0, "volume": 100_000, "vol_ratio": 3.0,
          "upper_wick_r": 0.3, "score": 3.3}
    monkeypatch.setattr(W, "detect_sc", lambda df: sc)
    monkeypatch.setattr(W, "detect_bc", lambda df: bc)

    seen_lengths = []
    real_detect_ar = W.detect_ar.__wrapped__ if hasattr(W.detect_ar, "__wrapped__") else W.detect_ar

    def spy_detect_ar(frame, sc_idx):
        seen_lengths.append(len(frame))
        return real_detect_ar(frame, sc_idx)

    monkeypatch.setattr(W, "detect_ar", spy_detect_ar)
    W.run_detectors(dfm)
    assert seen_lengths and seen_lengths[0] == len(dfm)
