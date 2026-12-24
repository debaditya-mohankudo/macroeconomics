"""The Wyckoff phase describes the chart; it must not move the score (task:080aada9)."""

from datetime import datetime

import pytest

from stock_tracker.utils.update_run import (
    SIGNAL_WEIGHT_TABLE, _event_notes, _phase_label, confidence_signals,
)


def _signal(phase, mode="accumulation_watch"):
    out = confidence_signals({"close": 100.0}, {"result": {"phase": phase}}, {}, {}, {}, mode)
    return out["signals"]["wyckoff_phase"]


@pytest.mark.parametrize("mode", ["accumulation_watch", "distribution_watch"])
@pytest.mark.parametrize("phase", ["Accumulation-D", "Accumulation-E", "Distribution-E",
                                   "Structure-Violated", "Distribution-Invalidated"])
def test_phase_never_leans(phase, mode):
    sig = _signal(phase, mode)
    assert (sig["weight"], sig["lean"], sig["thesis_lean"]) == ("zero", None, None)


def test_weight_table_agrees():
    assert SIGNAL_WEIGHT_TABLE["wyckoff_phase"]["weight"] == "zero"


def test_structure_violated_is_still_a_warning():
    assert "downside risk" in _signal("Structure-Violated")["warning"]
    assert "warning" not in _signal("Accumulation-D")


def test_distribution_invalidated_label():
    assert _phase_label("!", "distribution") == "Distribution-Invalidated"
    assert _phase_label("!") == "Structure-Violated"


def test_failed_breakout_is_noted_but_not_as_an_sos():
    notes = _event_notes({"failed_sos": {"date": datetime(2026, 1, 2)}})
    assert notes == "Failed breakout 2026-01-02"
