import sqlite3
from datetime import date

from stock_tracker.utils import factor_snapshots as fs

KW = dict(slug="s", graph_file="g.json", as_of="2026-09-16", target="t", p_baseline=0.5,
          p_target=0.87, evidence={"a": 1}, marginals={"a": 1.0, "t": 0.87}, weights={"high": 2.0})


def closes(n, start=date(2026, 9, 14)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append((d, 100.0 + len(out)))
        d = date.fromordinal(d.toordinal() + 1)
    return out


def test_record_is_idempotent_on_same_evidence(tmp_path):
    db = fs.init_db(str(tmp_path / "f.db"))
    assert fs.record_snapshot(db, **KW) is True
    assert fs.record_snapshot(db, **KW) is False


def test_rerun_with_new_evidence_replaces_that_days_row(tmp_path):
    db = fs.init_db(str(tmp_path / "f.db"))
    assert fs.record_snapshot(db, **KW) is True
    assert fs.record_snapshot(db, **{**KW, "evidence": {"a": 0}}) is True
    rows = db.execute("select evidence_json from factor_snapshots").fetchall()
    assert rows == [('{"a": 0}',)]
    # another day is untouched
    assert fs.record_snapshot(db, **{**KW, "as_of": "2026-09-17"}) is True
    assert db.execute("select count(*) from factor_snapshots").fetchone()[0] == 2


def test_record_is_not_deduped_across_different_weights(tmp_path):
    # A calibration fit re-running the same (slug, as_of, evidence) under a
    # different weight table must land a new, comparable row rather than
    # being silently ignored as "already stored".
    db = fs.init_db(str(tmp_path / "f.db"))
    assert fs.record_snapshot(db, **KW) is True
    assert fs.record_snapshot(db, **{**KW, "weights": {"high": 3.0}}) is True
    assert db.execute("select count(*) from factor_snapshots").fetchone()[0] == 2
    assert fs.record_snapshot(db, **{**KW, "weights": {"high": 3.0}}) is False


def test_backfill_leaves_horizons_null_until_bars_exist(tmp_path):
    db = fs.init_db(str(tmp_path / "f.db"))
    fs.record_snapshot(db, **KW)
    # 09-14 Mon .. 09-16 Wed is the base; only 3 bars after it -> 1d filled, 5d/20d not
    fs.backfill_outcomes(db, lambda s: "X", fetch=lambda t, start: closes(6))
    base, r1, r5, r20 = db.execute("select base_price, ret_1d, ret_5d, ret_20d from factor_snapshots").fetchone()
    assert base == 102.0 and round(r1, 5) == round(103 / 102 - 1, 5)
    assert r5 is None and r20 is None


def test_backfill_fills_all_horizons_and_stops_retrying(tmp_path):
    db = fs.init_db(str(tmp_path / "f.db"))
    fs.record_snapshot(db, **KW)
    calls = []
    fetch = lambda t, start: (calls.append(1), closes(40))[1]
    assert fs.backfill_outcomes(db, lambda s: "X", fetch=fetch) == 1
    assert db.execute("select ret_20d from factor_snapshots").fetchone()[0] is not None
    assert fs.backfill_outcomes(db, lambda s: "X", fetch=fetch) == 0  # ret_20d set -> not selected
    assert len(calls) == 1


def test_base_is_last_close_on_or_before_as_of():
    r = fs._returns(closes(10), date(2026, 9, 19))  # Saturday -> Friday 09-18 is base
    assert r["base_price"] == 104.0


def test_backfill_skips_slug_with_no_ticker_instead_of_aborting(tmp_path):
    db = fs.init_db(str(tmp_path / "f.db"))
    fs.record_snapshot(db, **{**KW, "slug": "no-ticker-slug"})
    fs.record_snapshot(db, **{**KW, "slug": "s"})

    def ticker_for(slug):
        if slug == "no-ticker-slug":
            raise FileNotFoundError(f"no config for {slug}")
        return "X"

    n = fs.backfill_outcomes(db, ticker_for, fetch=lambda t, start: closes(40))
    assert n == 1  # only "s" filled
    rows = dict(db.execute("select slug, ret_20d from factor_snapshots").fetchall())
    assert rows["no-ticker-slug"] is None
    assert rows["s"] is not None
