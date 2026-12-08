import pytest

from stock_tracker.utils.quarter_format import normalize, validate


def test_canonical_form_passes_through_unchanged():
    assert normalize("FY27-Q1") == "FY27-Q1"


def test_legacy_form_converted_to_canonical():
    assert normalize("Q1FY27") == "FY27-Q1"


def test_legacy_form_all_quarters():
    for q in "1234":
        assert normalize(f"Q{q}FY26") == f"FY26-Q{q}"


def test_garbage_input_raises():
    with pytest.raises(ValueError, match="Unrecognized quarter format"):
        normalize("2026-Q1")


def test_validate_accepts_canonical():
    validate("FY27-Q1")  # should not raise


def test_validate_rejects_legacy():
    with pytest.raises(ValueError, match="not canonical"):
        validate("Q1FY27")


def test_validate_rejects_garbage():
    with pytest.raises(ValueError):
        validate("nonsense")


def test_canonical_sorts_correctly_across_fiscal_years():
    # The whole point of the canonical form: lexicographic sort must match
    # chronological order, unlike "Q1FY27" vs "Q4FY26" which sorts wrong.
    quarters = ["FY26-Q4", "FY27-Q1", "FY26-Q1", "FY27-Q2"]
    assert sorted(quarters) == ["FY26-Q1", "FY26-Q4", "FY27-Q1", "FY27-Q2"]
