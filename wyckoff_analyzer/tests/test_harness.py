"""
Tests for run_detectors() and the walk-forward harness (task 712ed435).

The equivalence test is the point of this file: run_detectors() was extracted from
analyze(), and a previous extraction attempt (wyckoff_engine, commit 3be9b18) silently
dropped has_downtrend detection and was reverted. These assertions pin the extraction
to the same values the individual detectors produce when called directly.
"""

import pytest

import wyckoff_accumulation_analyzer as W


# ══════════════════════════════════════════════════════════════
# run_detectors() matches the hand-wired chain
# ══════════════════════════════════════════════════════════════
def test_run_detectors_matches_direct_chain(hm, hm_events, hm_dist):
    res = W.run_detectors(hm)
    ev = res["events"]

    assert ev["sc"]["idx"] == hm_events["sc"]["idx"]
    assert ev["ps"]["idx"] == hm_events["ps"]["idx"]
    assert ev["ar"]["idx"] == hm_events["ar"]["idx"]
    assert [s["idx"] for s in ev["sts"]] == [s["idx"] for s in hm_events["sts"]]
    assert ev["spring"]["idx"] == hm_events["spring"]["idx"]
    assert ev["sos"] == hm_events["sos"]

    assert res["dist_events"]["bc"]["idx"] == hm_dist["bc"]["idx"]
    assert (res["dist_events"]["sow"] is None) == (hm_dist["sow"] is None)
    if hm_dist["sow"] is not None:
        assert res["dist_events"]["sow"]["idx"] == hm_dist["sow"]["idx"]


def test_run_detectors_computes_real_downtrend(hm):
    """
    Regression guard for the specific defect that sank the wyckoff_engine
    extraction: has_downtrend hardcoded to False, which silently changes
    accumulation_score.
    """
    res = W.run_detectors(hm)
    expected_dt, expected_decline = W.detect_prior_downtrend(hm, res["events"]["sc"]["idx"])

    assert bool(res["has_downtrend"]) is bool(expected_dt)
    assert bool(res["has_downtrend"]) is True, "downtrend must be detected, not stubbed"
    assert res["decline"] == pytest.approx(expected_decline, abs=1e-6)
    assert "Prior downtrend" in res["score_info"]["breakdown"]


def test_run_detectors_verdicts(hm):
    """
    dist_phase_info moved E/70 -> D/60 when task c7937fbf bounded the distribution
    search: the E rating depended on an LPSY and SOW drawn from bars after the SC,
    which belong to the newer accumulation structure.
    """
    res = W.run_detectors(hm)
    assert res["phase_info"][0] == "C"
    assert res["score_info"]["total"] == 75
    assert res["dist_phase_info"][0] == "D"
    assert res["dist_score_info"]["total"] == 60


def test_reconciled_verdict_is_single_and_accumulation(hm):
    v = W.run_detectors(hm)["verdict"]
    assert v["bias"] == "accumulation"
    assert (v["phase"], v["score"]) == ("C", 75)
    assert v["superseded"]["kind"] == "distribution"


def test_reconcile_picks_the_more_recent_climax():
    """Unit-level: whichever climax is later anchors the live structure."""
    acc = ("C", "acc desc", 75)
    dist = ("E", "dist desc", 90)
    acc_s = {"total": 75, "label": "Strong accumulation"}
    dist_s = {"total": 70, "label": "High distribution risk"}
    early = {"idx": 10, "date": "2025-01-01"}
    late = {"idx": 400, "date": "2026-01-01"}

    assert W.reconcile(late, early, acc, acc_s, dist, dist_s)["bias"] == "accumulation"
    assert W.reconcile(early, late, acc, acc_s, dist, dist_s)["bias"] == "distribution"


def test_reconcile_handles_missing_structures():
    acc = ("C", "d", 75); dist = ("E", "d", 90)
    s = {"total": 1, "label": "x"}
    anchor = {"idx": 5, "date": "2026-01-01"}

    assert W.reconcile(None, None, acc, s, dist, s)["bias"] == "none"
    assert W.reconcile(anchor, None, acc, s, dist, s)["bias"] == "accumulation"
    assert W.reconcile(None, anchor, acc, s, dist, s)["bias"] == "distribution"
    # nothing to supersede when only one structure exists
    assert W.reconcile(anchor, None, acc, s, dist, s)["superseded"] is None


def test_run_detectors_phase_b_default_shape(hm):
    """Both no-SC and no-AR paths must return the same phase_b keys as the real one."""
    real = W.run_detectors(hm)["phase_b"]
    stub = W.run_detectors(hm.iloc[:W.VOL_WINDOW + 5])["phase_b"]
    assert set(stub) == set(real) == set(W._PHASE_B_EMPTY)


def test_run_detectors_survives_short_frame(hm):
    """A frame too short for any structure must not raise."""
    res = W.run_detectors(hm.iloc[:W.VOL_WINDOW + 5])
    assert res["events"]["sc"] is None
    assert res["events"]["sts"] == [] and res["events"]["lps"] == []
    assert res["phase_info"][0] == "?"


# ══════════════════════════════════════════════════════════════
# walk_forward()
# ══════════════════════════════════════════════════════════════
def test_walk_forward_shape(hm):
    rows = W.walk_forward(hm, step=5)
    assert len(rows) == 27
    assert rows[-1]["asof"] == hm.index[-1].date()
    assert set(rows[0]) == {"asof", "phase", "sc_anchor", "close",
                            "score", "dist_phase", "changed"}
    assert rows[0]["changed"] is False  # nothing to compare against


def test_walk_forward_is_monotonic_in_time(hm):
    rows = W.walk_forward(hm, step=5)
    assert [r["asof"] for r in rows] == sorted(r["asof"] for r in rows)


def test_walk_forward_reproduces_known_sequence(hm):
    """
    The sequence that exposed the spring/violation collision (task b3ed604b).

    Before that fix a 0.10% breach of the SC low flipped the verdict to
    '! Structure Violated, confidence 0' on 2026-06-29, then back to 'C Spring
    detected, 75/100 Strong' one week later off the same bars. It now reads
    'C? possible spring in progress', so B -> C? -> C is a coherent progression
    rather than a contradiction at the exact point the answer matters.
    """
    rows = {str(r["asof"]): r for r in W.walk_forward(hm, step=5)}

    assert rows["2026-06-22"]["phase"] == "B"
    assert rows["2026-06-29"]["phase"] == "C?"
    assert rows["2026-07-06"]["phase"] == "C"

    # ...and the SC anchor never moved across that transition — it was a genuine
    # classification whipsaw, not the SC re-anchoring underneath it.
    anchors = {rows[d]["sc_anchor"] for d in ("2026-06-22", "2026-06-29", "2026-07-06")}
    assert len(anchors) == 1


def test_deep_break_is_still_a_violation(hm):
    """
    The fix must not swallow real violations. Early-2026 slices sit far below their
    SC anchor and must keep reporting '!'.
    """
    rows = {str(r["asof"]): r for r in W.walk_forward(hm, step=5)}
    assert rows["2026-01-16"]["phase"] == "!"
    assert rows["2026-03-02"]["phase"] == "!"


def test_walk_forward_anchor_rebases_after_new_sc(hm):
    """Before the 2026-03-10 SC exists in the data, the anchor is an older bar."""
    rows = {str(r["asof"]): r for r in W.walk_forward(hm, step=5)}
    assert str(rows["2026-03-02"]["sc_anchor"]) == "2025-07-29"
    assert str(rows["2026-03-10"]["sc_anchor"]) == "2026-03-10"


def test_walk_forward_step_changes_granularity(hm):
    assert len(W.walk_forward(hm, step=10)) < len(W.walk_forward(hm, step=5))
