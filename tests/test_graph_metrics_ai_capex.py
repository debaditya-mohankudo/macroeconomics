"""record() / latest_as_of(): the 'already fetched?' check the ai-capex loader resumes from."""
from stock_tracker.utils import graph_metrics as gm


def test_record_and_resume_point(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    assert gm.latest_as_of(con, gm.AI_CAPEX, "hbm_supply", "mu_close") is None
    gm.record(con, gm.AI_CAPEX, "hbm_supply", "mu_close", "2026-10-01", 1097.39, "usd", "yfinance")
    gm.record(con, gm.AI_CAPEX, "hbm_supply", "mu_close", "2026-09-30", 1065.11, "usd", "yfinance")
    assert gm.latest_as_of(con, gm.AI_CAPEX, "hbm_supply", "mu_close") == "2026-10-01"


def test_same_day_two_sources_both_kept(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    for src, v in (("fred:DGS10", 5.29), ("yfinance:^TNX", 5.24)):
        gm.record(con, gm.AI_CAPEX, "us_treasury_yields", "y10", "2026-10-01", v, "pct", src)
    assert len(gm.series(con, "us_treasury_yields", "y10")) == 2


def test_record_rejects_bad_confidence(tmp_path):
    import pytest
    con = gm.init_db(tmp_path / "m.db")
    with pytest.raises(ValueError):
        gm.record(con, gm.AI_CAPEX, "n", "m", "2026-10-01", 1.0, "u", "s", "guess")
