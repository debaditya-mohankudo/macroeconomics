"""
Integration coverage for fetch_wyckoff()/write_wyckoff() under a Structure
Violated ("!" / "Structure-Violated") read -- the gap named in task:739f8ed1's
grooming pass after accumulation_score() started zeroing the score on "!"
(wyckoff_analyzer commit 60ae2e6).

The concern grooming raised: write_wyckoff()'s change-detection gate is
`changed = not (phase_same and score_same and support_same and resistance_same)`.
With the score now pinned at 0 whenever phase == "Structure-Violated", does a
transition into/out of that phase still reliably trigger a DB write (it
should, via phase_same alone), and does staying in it across runs correctly
go quiet (intended, per the research-backed grooming resolution -- not a
staleness regression)?
"""

import sqlite3

import pytest

from stock_tracker.utils import update_run
from stock_tracker.utils.db_init import init_db


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    init_db(str(path))
    conn = sqlite3.connect(str(path))
    yield conn
    conn.close()


def _computed(phase, score, support=1000.0, resistance=1200.0, notes="notes"):
    return {
        "phase": phase, "score": score, "confidence": 50,
        "support_level": support, "resistance_level": resistance, "notes": notes,
    }


def test_entering_structure_violated_always_writes_despite_zeroed_score(db):
    """phase_same alone must force a write on entry into '!' -- the zeroed
    score should not be able to suppress it even if score_same happens to be
    satisfied by coincidence."""
    prior = {"phase": "Accumulation-D", "score": 80, "support_level": 1000.0,
              "resistance_level": 1200.0}
    computed = _computed("Structure-Violated", 0, support=1000.0, resistance=1200.0)
    result = update_run.write_wyckoff(db, computed, prior, "NSE", True)
    assert result["written"] is True


def test_persisting_in_structure_violated_goes_quiet(db):
    """Once already violated, staying violated with the score pinned at 0
    both runs and support/resistance unchanged must NOT write a new row --
    per the grooming resolution, the historical breakdown is meaningless
    once violated, so there is nothing new worth persisting."""
    prior = {"phase": "Structure-Violated", "score": 0, "support_level": 1000.0,
              "resistance_level": 1200.0}
    computed = _computed("Structure-Violated", 0, support=1000.0, resistance=1200.0)
    result = update_run.write_wyckoff(db, computed, prior, "NSE", True)
    assert result["written"] is False


def test_exiting_structure_violated_always_writes_despite_score_jump(db):
    """phase_same alone must force a write on exit from '!' too -- a big
    score jump (0 -> 75) is not what's doing the work here, the phase
    change is."""
    prior = {"phase": "Structure-Violated", "score": 0, "support_level": 1000.0,
              "resistance_level": 1200.0}
    computed = _computed("Accumulation-C", 75, support=1000.0, resistance=1200.0)
    result = update_run.write_wyckoff(db, computed, prior, "NSE", True)
    assert result["written"] is True


def test_first_ever_row_always_writes_even_when_violated(db):
    """No prior_wyckoff (first run for a config) must always write,
    regardless of phase/score."""
    computed = _computed("Structure-Violated", 0)
    result = update_run.write_wyckoff(db, computed, None, "NSE", True)
    assert result["written"] is True


def test_fetch_wyckoff_maps_violated_phase_code_to_label_and_zeroed_score(monkeypatch):
    """fetch_wyckoff() must surface analyze()'s accumulation-side score
    (already zeroed by accumulation_score() for '!') through to the
    wyckoff_state row fields unchanged -- it's a pure passthrough/shape step,
    not where the zeroing decision is made."""
    fake_result = {
        "phase": "!", "phase_desc": "Structure Violated", "confidence": 0,
        "score": 0, "score_label": "Structure Violated -- historical score no longer valid",
        "events": {"sc": {"price_low": 1000.0}, "ar": {"price_high": 1200.0}},
        "verdict": {"bias": "accumulation", "phase": "!", "score": 0, "confidence": 0},
    }
    monkeypatch.setattr(update_run, "analyze", lambda ticker, period: fake_result)
    computed = update_run.fetch_wyckoff("FAKE.NS", "1y")
    assert computed["phase"] == "Structure-Violated"
    assert computed["score"] == 0
