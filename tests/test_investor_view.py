"""The investor block: trigger distances, stress rule, split-safe P/E, and hard_level drift."""

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from stock_tracker.utils import investor_view as iv

CONFIGS = sorted((Path(__file__).parent.parent / "stock_tracker/configs").glob("*.json"))


def series(values, end="2026-12-24"):
    return pd.Series(np.asarray(values, float), index=pd.bdate_range(end=end, periods=len(values)))


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.stem)
def test_hard_level_is_the_price_the_trigger_text_names(path):
    cfg = json.loads(path.read_text())
    level = cfg.get("hard_level")
    if level is not None:
        text = cfg["invalidation_trigger"].replace(",", "")
        assert f"{level:g}" in text or f"{level:.2f}" in text


def test_soft_needs_two_weekly_closes_and_hard_needs_one():
    d = iv.downside(95, series([110, 110, 95]), soft=100, hard=96)
    assert (d["soft"]["weeks_below"], d["soft"]["met"]) == (1, False)
    assert d["hard"]["met"] and d["hard"]["distance_pct"] == 1.1
    assert iv.downside(95, series([110]), None, None) == {"soft": None, "hard": None}


def test_an_unfinished_week_does_not_count_as_a_weekly_close():
    close = series([100] * 8 + [50, 50], end="2026-12-15")  # Monday and Tuesday at 50
    weekly = iv.weekly_closes(close, "NSE", now=datetime(2026, 12, 15, 18, 0))
    assert weekly.iloc[-1] == 100


def test_stress_rises_on_a_slide_and_eases_on_a_recovery():
    noise = 1 + 0.002 * np.sin(np.arange(300))
    slide = np.r_[np.full(280, 100.0), np.linspace(99, 75, 20)] * noise
    assert iv.price_stress(series(slide), {})["direction"] == "rising"
    recover = np.r_[np.full(200, 70.0), np.linspace(71, 100, 40), np.linspace(99, 88, 40), np.linspace(89, 100, 20)] * noise
    assert iv.price_stress(series(recover), {})["direction"] == "easing"
    assert iv.price_stress(series(np.full(300, 100.0) * noise), {})["direction"] == "steady"


def test_a_met_trigger_is_reported_even_with_a_short_history():
    met = {"hard": {"met": True}, "soft": None}
    assert iv.price_stress(series([1] * 50), met)["direction"] == "rising"
    assert iv.price_stress(series([1] * 50), {})["direction"] == "unknown"


def test_own_pe_is_dropped_when_the_share_count_is_stale_after_a_split():
    close = series([10.0] * 1300)
    income = {pd.Timestamp(f"{y}-03-31"): 100.0 for y in (2023, 2024, 2025)}
    info = {"sharesOutstanding": 100, "netIncomeToCommon": 100, "trailingEps": 1.0}
    assert iv.own_pe_history(info, income, close)["median"] == 10.0
    assert "median" not in iv.own_pe_history({**info, "sharesOutstanding": 5}, income, close)


def test_read_age_never_creates_a_db(tmp_path):
    missing = tmp_path / "x.db"
    assert iv.read_age(str(missing), date(2026, 12, 24))["stale"] and not missing.exists()
    con = sqlite3.connect(tmp_path / "y.db")
    con.execute("CREATE TABLE thesis_checkpoints (date TEXT)")
    con.execute("INSERT INTO thesis_checkpoints VALUES ('2026-12-09')")
    con.commit()
    assert iv.read_age(str(tmp_path / "y.db"), date(2026, 12, 24)) == {
        "last_checkpoint": "2026-12-09", "days": 15, "stale": True}


def test_render_says_broken_and_missing_plainly():
    text = iv.render({
        "name": "X", "price": 80.0, "price_date": "2026-12-24",
        "stress": {"direction": "rising", "why": ["hard trigger met"]},
        "downside": {"soft": None, "hard": {"level": 100.0, "distance_pct": 25.0, "weeks_below": 1, "met": True}},
        "low_52w": 70.0, "to_52w_low_pct": -12.5, "from_52w_high_pct": -40.0, "worst_1y_fall_pct": -45.0,
        "valuation": iv.valuation({}, 80.0, {}, {"note": "none"}), "next_results": None,
        "read_age": {"last_checkpoint": None, "days": None, "stale": True}})
    assert "hard 100.00 BROKEN (price is 20.0% under it, MET)" in text
    assert "soft: no level set" in text and "no trailing P/E" in text and "no checkpoint yet" in text
