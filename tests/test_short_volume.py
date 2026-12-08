"""
Offline coverage for the FINRA Reg SHO short-sale volume path
(parse_finra_short_volume / write_short_volume / update_short_volume) --
no network: fetches are monkeypatched.
"""

import sqlite3
from datetime import date

import pytest

from stock_tracker.utils import update_run
from stock_tracker.utils.db_init import init_db

SAMPLE = (
    "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n"
    "20260914|ORCK|10.0|0|20.0|Q\n"
    "20260914|ORCL|5629387.913727|25467|18296976.226538|B,Q,N\n"
    "20260914|BRK.B|100|0|400|B,Q,N\n"
)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    init_db(str(path))
    conn = sqlite3.connect(str(path))
    yield conn
    conn.close()


def _row(d, short_pct, total=1000):
    short = round(total * short_pct / 100)
    return {
        "date": d, "short_volume": short, "short_exempt_volume": 0,
        "finra_total_volume": total, "short_pct": short_pct, "markets": "B,Q,N",
    }


def test_parse_matches_exact_symbol_and_rounds():
    row = update_run.parse_finra_short_volume(SAMPLE, "ORCL")
    assert row == {
        "date": "2026-09-14", "short_volume": 5629388, "short_exempt_volume": 25467,
        "finra_total_volume": 18296976, "short_pct": 30.8, "markets": "B,Q,N",
    }


def test_parse_missing_symbol_raises():
    with pytest.raises(ValueError):
        update_run.parse_finra_short_volume(SAMPLE, "NVDA")


def test_class_share_symbol_mapping():
    assert update_run.finra_symbol("brk-b") == "BRK.B"
    assert update_run.parse_finra_short_volume(SAMPLE, update_run.finra_symbol("BRK-B"))["short_pct"] == 25.0


def test_baseline_null_until_ten_prior_rows(db):
    for i in range(1, 10):
        res = update_run.write_short_volume(db, _row(f"2026-08-{i:02d}", 40.0), 2000)
        assert res["result"]["avg_10d_short_pct"] is None
        assert res["result"]["delta_vs_avg_pp"] is None
    res = update_run.write_short_volume(db, _row("2026-08-10", 40.0), 2000)
    assert res["result"]["avg_10d_short_pct"] is None  # only 9 prior rows
    res = update_run.write_short_volume(db, _row("2026-08-11", 30.0), 2000)
    assert res["result"]["avg_10d_short_pct"] == 40.0
    assert res["result"]["delta_vs_avg_pp"] == -10.0
    assert res["result"]["finra_share_pct"] == 50.0


def test_baseline_uses_only_older_rows(db):
    # A newer row already present must not leak into an older row's baseline.
    for i in range(1, 11):
        update_run.write_short_volume(db, _row(f"2026-08-{i:02d}", 40.0), None)
    update_run.write_short_volume(db, _row("2026-08-20", 90.0), None)
    res = update_run.write_short_volume(db, _row("2026-08-11", 40.0), None)
    assert res["result"]["avg_10d_short_pct"] == 40.0
    assert res["result"]["finra_share_pct"] is None


def test_update_uses_price_history_volume(db, monkeypatch):
    db.execute("INSERT INTO price_history (date, volume) VALUES ('2026-09-14', 42049600)")
    monkeypatch.setattr(update_run, "fetch_finra_short_volume",
                        lambda t, d: update_run.parse_finra_short_volume(SAMPLE, "ORCL"))
    res = update_run.update_short_volume(db, "ORCL", "NYSE", target_date=date(2026, 9, 14))
    assert res["written"] is True
    assert res["result"]["finra_share_pct"] == 43.5


API_ROWS = [
    {"reportingFacilityCode": "NCTRF", "marketCode": "B", "tradeReportDate": "2026-09-14",
     "shortParQuantity": 100.4, "shortExemptParQuantity": 0, "totalParQuantity": 300.0},
    {"reportingFacilityCode": "NQTRF", "marketCode": "Q", "tradeReportDate": "2026-09-14",
     "shortParQuantity": 200.0, "shortExemptParQuantity": 5, "totalParQuantity": 600.0},
    {"reportingFacilityCode": "NYTRF", "marketCode": "N", "tradeReportDate": "2026-09-14",
     "shortParQuantity": 0.0, "shortExemptParQuantity": 0, "totalParQuantity": 100.0},
    {"reportingFacilityCode": "NQTRF", "marketCode": "Q", "tradeReportDate": "2026-09-11",
     "shortParQuantity": 50.0, "shortExemptParQuantity": 0, "totalParQuantity": 100.0},
]


def test_api_rows_sum_across_facilities_per_date():
    out = update_run.aggregate_finra_api_rows(API_ROWS)
    assert out["2026-09-14"] == {
        "date": "2026-09-14", "short_volume": 300, "short_exempt_volume": 5,
        "finra_total_volume": 1000, "short_pct": 30.0, "markets": "B,N,Q",
    }
    assert out["2026-09-11"]["short_pct"] == 50.0


def test_fetch_prefers_api(monkeypatch):
    monkeypatch.setattr(update_run, "fetch_finra_short_volume_range",
                        lambda t, s, e: update_run.aggregate_finra_api_rows(API_ROWS))
    monkeypatch.setattr(update_run, "_fetch_finra_cdn_text",
                        lambda d: pytest.fail("CDN must not be hit when the API has the row"))
    assert update_run.fetch_finra_short_volume("ORCL", date(2026, 9, 14))["short_pct"] == 30.0


def test_fetch_falls_back_to_cdn_when_api_fails(monkeypatch):
    def api_down(t, s, e):
        raise RuntimeError("api 500")
    monkeypatch.setattr(update_run, "fetch_finra_short_volume_range", api_down)
    monkeypatch.setattr(update_run, "_fetch_finra_cdn_text", lambda d: SAMPLE)
    assert update_run.fetch_finra_short_volume("ORCL", date(2026, 9, 14))["short_pct"] == 30.8


def test_fetch_raises_when_both_sources_empty(monkeypatch):
    monkeypatch.setattr(update_run, "fetch_finra_short_volume_range", lambda t, s, e: {})
    def cdn_403(d):
        raise RuntimeError("403")
    monkeypatch.setattr(update_run, "_fetch_finra_cdn_text", cdn_403)
    with pytest.raises(ValueError, match="no FINRA short-volume data"):
        update_run.fetch_finra_short_volume("ORCL", date(2026, 9, 15))


def test_update_fetch_failure_is_surfaced_not_written(db, monkeypatch):
    def boom(t, d):
        raise RuntimeError("404")
    monkeypatch.setattr(update_run, "fetch_finra_short_volume", boom)
    res = update_run.update_short_volume(db, "ORCL", "NYSE", target_date=date(2026, 9, 15))
    assert res["written"] is False
    assert "404" in res["result"]["error"]
    assert db.execute("SELECT COUNT(*) FROM short_volume").fetchone()[0] == 0
