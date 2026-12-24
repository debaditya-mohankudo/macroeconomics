"""Offline coverage for update_delivery's trailing 10-day baseline (the NSE fetch is monkeypatched)."""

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


@pytest.fixture
def write(db, monkeypatch):
    def _write(day, pct):
        quote = {"date": day, "qty_traded": 1000, "deliverable_qty": round(10 * pct), "delivery_pct": pct}
        monkeypatch.setattr(update_run, "fetch_delivery_pct", lambda ticker: quote)
        return update_run.update_delivery(db, "BOSCHLTD.NS")["result"]
    return _write


def test_first_row_has_no_baseline(write):
    for _ in range(2):  # a re-fetch must not turn the row into its own baseline
        res = write("2026-12-01", 40.0)
        assert res["avg_10d_delivery_pct"] is None
        assert res["delta_vs_avg_pp"] is None


def test_refetching_a_session_keeps_its_average(db, write):
    for i in range(1, 12):
        write(f"2026-12-{i:02d}", 90.0 if i == 1 else 40.0)  # day 1 is outside the 10-row window
    first = write("2026-12-14", 20.0)
    again = write("2026-12-14", 20.0)
    assert first["avg_10d_delivery_pct"] == again["avg_10d_delivery_pct"] == 40.0
    assert again["delta_vs_avg_pp"] == -20.0
    stored = db.execute("SELECT avg_10d_delivery_pct FROM delivery_data WHERE date = '2026-12-14'").fetchall()
    assert stored == [(40.0,)]


def test_newer_rows_do_not_leak_into_an_older_session(write):
    write("2026-12-01", 40.0)
    write("2026-12-03", 90.0)
    assert write("2026-12-02", 50.0)["avg_10d_delivery_pct"] == 40.0
