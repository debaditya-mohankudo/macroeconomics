"""
Characterization tests for the Wyckoff detectors.

READ THIS BEFORE UPDATING A FAILING ASSERTION.

These tests record what the detectors CURRENTLY do on a frozen HAPPSTMNDS.NS slice.
They are not a statement that the current behavior is correct — several values here
encode known bugs that other tasks in this epic will deliberately change:

  * task 182d6f97 shifts the rolling volume window, moving SC_VOL_RATIO.
  * task b3ed604b changes how a structure violation vs. a spring is classified.
  * task c7937fbf reconciles the accumulation and distribution verdicts, which
    today contradict each other (see test_accumulation_and_distribution_contradict).

When one of those lands, the right response is to look at the diff, confirm the new
value is the intended improvement, and update the constant here in the same commit.
The wrong response is to update it reflexively to make the suite green — that turns
the safety net into a rubber stamp.
"""

import pandas as pd
import pytest

import wyckoff_accumulation_analyzer as W

# ── Golden values: HAPPSTMNDS.NS 2y, 526 bars, 2024-06-18 → 2026-07-27 ──────────
#
# SC_VOL_RATIO/BC_VOL_RATIO updated by task 182d6f97, which added .shift(1) to the
# rolling volume baseline so a bar no longer inflates its own denominator
# (SC 12.2749 -> 30.7503, BC 16.2398 -> 80.6407). Only the measured ratios moved:
# every index, date, price and phase below is unchanged by that fix, and
# walk_forward stability was identical before and after.
SC_IDX, SC_DATE, SC_LOW, SC_VOL_RATIO = 430, "2026-03-10", 334.77, 30.7503
PS_IDX, PS_DATE, PS_LOW = 414, "2026-02-13", 361.51
AR_IDX, AR_DATE, AR_HIGH, AR_RALLY_PCT = 431, "2026-03-11", 449.95, 13.4474
ST_IDXS = [443, 451, 459, 473, 493, 499]
SPRING_IDX, SPRING_DATE, SPRING_LOW, SPRING_BREAK_PCT = 508, "2026-07-02", 331.79, 0.8876

BC_IDX, BC_DATE, BC_HIGH, BC_VOL_RATIO = 248, "2025-06-17", 661.14, 80.6407
DIST_AR_IDX, DIST_AR_LOW = 277, 591.07
UT_IDXS = [253, 258, 263, 278]

# SOW moved 486 -> 407 and LPSY 517 -> None in task c7937fbf. Both had been drawn
# from bars after the SC at 430, i.e. from the newer accumulation structure. Bounded
# to the bars this distribution may legitimately claim, its rating falls from
# "E / Confirmed markdown, 70" to "D / Distribution confirmed, 60" — and it is now
# reported as superseded history rather than as live risk.
SOW_IDX, SOW_DATE = 407, "2026-02-04"
LPSY_IDX, LPSY_DATE = None, None


def _date(event) -> str:
    return pd.Timestamp(event["date"]).strftime("%Y-%m-%d")


# ══════════════════════════════════════════════════════════════
# Fixture integrity — if these fail, nothing below is meaningful
# ══════════════════════════════════════════════════════════════
def test_fixture_shape(hm_raw):
    assert len(hm_raw) == 526
    assert str(hm_raw.index[0].date()) == "2024-06-18"
    assert str(hm_raw.index[-1].date()) == "2026-07-27"
    assert list(hm_raw.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert not hm_raw.isna().any().any()


# ══════════════════════════════════════════════════════════════
# Phase A — PS, SC, AR, ST
# ══════════════════════════════════════════════════════════════
def test_sc(hm):
    sc = W.detect_sc(hm)
    assert sc is not None
    assert sc["idx"] == SC_IDX
    assert _date(sc) == SC_DATE
    assert sc["price_low"] == pytest.approx(SC_LOW, abs=0.01)
    assert sc["vol_ratio"] == pytest.approx(SC_VOL_RATIO, abs=1e-3)


def test_ps(hm):
    ps = W.detect_ps(hm, SC_IDX)
    assert ps is not None
    assert ps["idx"] == PS_IDX
    assert _date(ps) == PS_DATE
    assert ps["price_low"] == pytest.approx(PS_LOW, abs=0.01)


def test_ar(hm):
    ar = W.detect_ar(hm, SC_IDX)
    assert ar is not None
    assert ar["idx"] == AR_IDX
    assert _date(ar) == AR_DATE
    assert ar["price_high"] == pytest.approx(AR_HIGH, abs=0.01)
    assert ar["rally_pct"] == pytest.approx(AR_RALLY_PCT, abs=1e-3)


def test_sts(hm_events):
    assert [int(s["idx"]) for s in hm_events["sts"]] == ST_IDXS


def test_sts_never_break_below_sc_low(hm_events):
    """A test that breaks the SC low is a spring by definition, not an ST."""
    sc_low = hm_events["sc"]["price_low"]
    for st in hm_events["sts"]:
        assert st["price_low"] >= sc_low * 0.995


def test_phase_b(hm_events):
    pb = hm_events["phase_b"]
    assert pb["quality"] == "Strong"
    assert pb["score"] == pytest.approx(97.6, abs=0.1)
    assert bool(pb["vol_contraction"]) is True


def test_prior_downtrend(hm):
    has_dt, decline = W.detect_prior_downtrend(hm, SC_IDX)
    assert bool(has_dt) is True
    assert decline == pytest.approx(36.4878, abs=1e-3)


# ══════════════════════════════════════════════════════════════
# Rolling baselines exclude the bar being measured (task 182d6f97)
# ══════════════════════════════════════════════════════════════
def test_vol_avg_excludes_own_bar(hm_raw, hm):
    """
    vol_avg at bar i must be the mean of bars i-20..i-1, not i-19..i. Without the
    shift a climax bar inflates its own baseline and reads far weaker than it is.
    """
    i = SC_IDX
    expected = hm_raw["Volume"].iloc[i - W.VOL_WINDOW:i].mean()
    assert hm["vol_avg"].iloc[i] == pytest.approx(expected, rel=1e-9)


def test_range_avg_excludes_own_bar(hm_raw, hm):
    i = SC_IDX
    rng = hm_raw["High"] - hm_raw["Low"]
    assert hm["range_avg"].iloc[i] == pytest.approx(rng.iloc[i - W.VOL_WINDOW:i].mean(),
                                                    rel=1e-9)


def test_first_bars_have_no_baseline(hm):
    """Shifting costs one extra warm-up bar; nothing downstream may read it."""
    assert hm["vol_avg"].iloc[:W.VOL_WINDOW].isna().all()
    assert bool(pd.notna(hm["vol_avg"].iloc[W.VOL_WINDOW]))


# ══════════════════════════════════════════════════════════════
# Phase C / D — spring, SOS
# ══════════════════════════════════════════════════════════════
def test_spring(hm_events):
    sp = hm_events["spring"]
    assert sp is not None
    assert sp["idx"] == SPRING_IDX
    assert _date(sp) == SPRING_DATE
    assert sp["price_low"] == pytest.approx(SPRING_LOW, abs=0.01)
    assert sp["break_pct"] == pytest.approx(SPRING_BREAK_PCT, abs=1e-3)
    assert sp["break_pct"] <= W.SPRING_MAX_BREAK * 100


def test_no_sos_yet(hm_events):
    """No sustained break above the AR high in this window."""
    assert hm_events["sos"] is None


def test_spring_cannot_fire_in_final_bars(hm, hm_events):
    """
    detect_spring iterates range(search_from, len(df) - SPRING_RECOVER_BARS), so it
    structurally cannot confirm a spring inside the last SPRING_RECOVER_BARS bars.
    Confirmation lag, not a defect — but it is why an 'unconfirmed' state is needed
    (task b3ed604b).
    """
    assert hm_events["spring"]["idx"] <= len(hm) - W.SPRING_RECOVER_BARS - 1


# ══════════════════════════════════════════════════════════════
# Accumulation verdict
# ══════════════════════════════════════════════════════════════
def test_accumulation_phase_and_score(hm, hm_events):
    has_dt, _ = W.detect_prior_downtrend(hm, hm_events["sc"]["idx"])

    letter, desc, conf = W.classify_phase(hm_events, hm)
    assert (letter, conf) == ("C", 75)
    assert "Spring" in desc

    score = W.accumulation_score(hm_events, hm_events["phase_b"], has_dt)
    assert score["total"] == 75
    assert score["label"] == "Strong accumulation"


# ══════════════════════════════════════════════════════════════
# Distribution
# ══════════════════════════════════════════════════════════════
def test_bc(hm_dist):
    bc = hm_dist["bc"]
    assert bc is not None
    assert bc["idx"] == BC_IDX
    assert _date(bc) == BC_DATE
    assert bc["price_high"] == pytest.approx(BC_HIGH, abs=0.01)
    assert bc["vol_ratio"] == pytest.approx(BC_VOL_RATIO, abs=1e-3)


def test_dist_ar(hm_dist):
    dar = hm_dist["ar"]
    assert dar["idx"] == DIST_AR_IDX
    assert dar["price_low"] == pytest.approx(DIST_AR_LOW, abs=0.01)


def test_uts(hm_dist):
    assert [int(u["idx"]) for u in hm_dist["uts"]] == UT_IDXS


def test_utad_absent(hm_dist):
    assert hm_dist["utad"] is None


def test_sow_and_lpsy(hm_dist):
    sow, lpsy = hm_dist["sow"], hm_dist["lpsy"]
    assert sow["idx"] == SOW_IDX and _date(sow) == SOW_DATE
    assert lpsy is LPSY_IDX is None, "no LPSY survives inside the bounded window"


def test_distribution_phase_and_score(hm, hm_dist):
    has_up, _ = W.detect_prior_uptrend(hm, hm_dist["bc"]["idx"])

    letter, _, conf = W.classify_dist_phase(hm_dist)
    assert (letter, conf) == ("D", 80)
    assert W.distribution_score(hm_dist, has_up)["total"] == 60


# ══════════════════════════════════════════════════════════════
# Reconciliation (task c7937fbf)
# ══════════════════════════════════════════════════════════════
def test_accumulation_and_distribution_do_not_contradict(hm):
    """
    The analyzer used to report 'Phase C / Strong accumulation 75' and 'Phase E /
    Confirmed markdown 70' for the same stock on the same day. There is now one
    verdict, and the older structure is labelled as superseded history.
    """
    res = W.run_detectors(hm)
    verdict = res["verdict"]

    assert verdict["bias"] == "accumulation"
    assert verdict["phase"] == "C"
    assert verdict["score"] == 75

    sup = verdict["superseded"]
    assert sup is not None and sup["kind"] == "distribution"
    assert res["dist_events"]["bc"]["idx"] < res["events"]["sc"]["idx"]


def test_sow_does_not_cross_into_later_structure(hm):
    """
    detect_sow scanned bc_idx+5 → len(df) and picked bar 486, well past the SC at
    430, attributing a new-structure markdown bar to the resolved distribution.
    """
    res = W.run_detectors(hm)
    sow = res["dist_events"]["sow"]
    sc_idx = res["events"]["sc"]["idx"]
    if sow is not None:
        assert sow["idx"] < sc_idx, (
            f"SOW at {sow['idx']} sits after the SC at {sc_idx}"
        )


def test_bounding_is_what_prevents_the_crossover(hm, hm_dist_unbounded):
    """The unbounded chain still reaches past the SC — bounding is doing the work."""
    sc_idx = W.detect_sc(hm)["idx"]
    assert hm_dist_unbounded["sow"]["idx"] > sc_idx


def test_utad_respects_volume_ceiling(hm):
    utad = W.run_detectors(hm)["dist_events"]["utad"]
    if utad is not None:
        assert utad["vol_ratio"] <= W.UTAD_MAX_VOL_RATIO


def test_uts_and_utad_share_a_horizon(hm, hm_dist):
    """Both describe the same distribution window (DIST_SEARCH_BARS)."""
    bc_idx = hm_dist["bc"]["idx"]
    horizon = bc_idx + W.DIST_SEARCH_BARS
    for ut in hm_dist["uts"]:
        assert ut["idx"] < horizon
    if hm_dist["utad"] is not None:
        assert hm_dist["utad"]["idx"] < horizon
