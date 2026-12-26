from datetime import date, datetime, time, timedelta

import pytest

from stock_tracker.utils import paper_trades as pt

D1, D2, D3 = date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)
NIGHT = datetime(2026, 12, 30, 20, 0, tzinfo=pt.IST)


def session(day, *moves, start=100.0, last=time(15, 25)):
    """Bars at 09:15, 09:20, ... from (o, h, l, c) moves, then flat to `last`."""
    ts = datetime.combine(day, time(9, 15), tzinfo=pt.IST)
    out = []
    for m in moves or [(start,) * 4]:
        out.append((ts, *map(float, m)))
        ts += timedelta(minutes=5)
    c = out[-1][4]
    out.append((datetime.combine(day, last, tzinfo=pt.IST), c, c, c, c))
    return out


@pytest.fixture
def con(tmp_path):
    return pt.connect(str(tmp_path / "p.db"))


def go(con, bars, now=NIGHT):
    return pt.run(con, now, fetch=lambda s, since, n: [b for b in bars if b[0].date() >= since])


def trades(con):
    return con.execute("SELECT * FROM trades WHERE symbol='GOLDBEES.NS' ORDER BY id").fetchall()


def test_target_nets_one_percent_and_reenters_next_session(con):
    go(con, session(D1, (100, 100, 100, 100), (100, 102, 100, 102)) + session(D2, start=102))
    a, b = trades(con)
    assert a["reason"] == "target" and a["exit"] == pytest.approx(101.3)
    assert a["net_pct"] == pytest.approx(1.0, abs=0.01)
    assert b["entry_date"] == D2.isoformat() and b["exit"] is None


def test_bar_touching_both_levels_is_a_stop(con):
    go(con, session(D1, (100, 100, 100, 100), (100, 105, 95, 100)))
    assert trades(con)[0]["reason"] == "stop"
    assert trades(con)[0]["exit"] == pytest.approx(97)


def test_gap_below_stop_fills_at_the_open(con):
    go(con, session(D1) + session(D2, start=94))
    t = trades(con)[0]
    assert (t["reason"], t["exit"]) == ("stop (gap)", 94)


def test_rerun_changes_nothing(con):
    bars = session(D1) + session(D2)
    assert go(con, bars)["logged"] == 4
    before = [tuple(r) for r in con.execute("SELECT * FROM days")]
    assert go(con, bars)["status"] == "no new session"
    assert [tuple(r) for r in con.execute("SELECT * FROM days")] == before


def test_daily_runs_equal_one_catch_up_run(con, tmp_path):
    bars = session(D1) + session(D2, start=94) + session(D3, start=95)
    for d in (D1, D2, D3):
        go(con, [b for b in bars if b[0].date() <= d], datetime.combine(d, time(16, 15), tzinfo=pt.IST))
    other = pt.connect(str(tmp_path / "q.db"))
    go(other, bars)
    for q in ("SELECT * FROM days ORDER BY 1, 2",
              "SELECT symbol, entry_date, exit_time, exit, net_pnl FROM trades ORDER BY 1, 2"):
        assert [tuple(r) for r in con.execute(q)] == [tuple(r) for r in other.execute(q)]


def test_unfinished_newest_session_waits(con):
    bars = session(D1) + session(D2, last=time(13, 0))
    assert go(con, bars)["logged"] == 2
    assert go(con, session(D2))["logged"] == 2


def test_older_short_session_is_used_and_noted(con):
    go(con, session(D1, last=time(13, 0)) + session(D2))
    assert con.execute("SELECT note FROM days ORDER BY day LIMIT 1").fetchone()[0] == "short session"


def test_session_still_open_is_not_logged(con):
    assert go(con, session(D1), datetime.combine(D1, time(15, 40), tzinfo=pt.IST))["logged"] == 0


def test_split_sized_jump_is_an_error_and_logs_nothing(con):
    r = go(con, session(D1) + session(D2, start=10))
    assert r["status"] == "error" and "split" in r["errors"][0]
    assert con.execute("SELECT COUNT(*) FROM days WHERE day=?", (D2.isoformat(),)).fetchone()[0] == 0


def test_one_symbol_failing_does_not_stop_the_other(con):
    def fetch(symbol, since, now):
        if symbol.startswith("GOLD"):
            raise OSError("down")
        return session(D1)
    r = pt.run(con, NIGHT, fetch=fetch)
    assert r["logged"] == 1 and "GOLDBEES.NS: OSError: down" in r["errors"]
    assert con.execute("SELECT status FROM runs").fetchone()[0] == "error"


def test_history_older_than_yahoo_keeps_raises():
    with pytest.raises(RuntimeError, match="history"):
        pt.fetch_bars("GOLDBEES.NS", date(2026, 10, 1), NIGHT)


def test_works_in_a_year_the_holiday_list_does_not_cover(con):
    assert go(con, session(date(2027, 1, 4)), datetime(2027, 1, 4, 17, tzinfo=pt.IST))["logged"] == 2
