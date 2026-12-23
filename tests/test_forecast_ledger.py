"""scripts/forecast_ledger.py: the gate, judging rules and scoring, with no network."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import forecast_ledger as fl  # noqa: E402

T0 = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
JAN = "KXFEDDECISION-27JAN-H25"
U3 = "KXU3-26DEC-T3.9"


def market(ticker, mid=0.5, result="", close="2027-01-27T18:59:00Z"):
    return {"ticker": ticker, "yes_bid_dollars": f"{mid - .01:.4f}", "yes_ask_dollars": f"{mid + .01:.4f}",
            "last_price_dollars": f"{mid:.4f}", "result": result, "close_time": close}


def data(day="2026-12-23", odds=None, levels=None, **kw):
    base = {"par_2y": 4.85, "breakeven5": 2.16, "hy_oas": 3.58, "brent_close": 88.0} | (levels or {})
    d = {"markets": {t: market(t, (odds or {}).get(t, .5)) for t in fl.QUESTIONS},
         "levels": {k: [day, v] for k, v in base.items()},
         "fed_items": [["g1", "2026-12-18T16:00:00+00:00", "Old speech"]],
         "press": [], "errors": []}
    return d | kw


@pytest.fixture
def con():
    c = fl.connect(":memory:")
    yield c
    c.close()


def go(con, d, now=T0):
    return fl.run(con, now=now, collector=lambda *_: d)


@pytest.fixture
def judged(con):
    r = go(con, data())
    fl.judge(con, r["run"], now=T0)
    return con


def test_first_run_opens_then_quiet_run_is_unchanged(judged):
    r = go(judged, data(), T0 + timedelta(hours=3))
    assert r["gate"] == "unchanged" and r["reasons"] == [] and "questions" not in r


def test_unjudged_run_does_not_become_the_reference(con):
    go(con, data())
    assert go(con, data(), T0 + timedelta(hours=1))["gate"] == "judge"


def test_slow_drift_adds_up_against_the_judged_run(judged):
    gates = [go(judged, data(odds={JAN: p}), T0 + timedelta(hours=h))["gate"]
             for h, p in ((3, .52), (6, .54), (9, .55))]
    assert gates == ["unchanged", "unchanged", "judge"]


@pytest.mark.parametrize("levels,opens", [({"par_2y": 4.93}, True), ({"par_2y": 4.92}, False),
                                          ({"brent_close": 95.1}, True), ({"brent_close": 94.9}, False)])
def test_level_thresholds(judged, levels, opens):
    r = go(judged, data(levels=levels), T0 + timedelta(hours=3))
    assert (r["gate"] == "judge") is opens


def test_scheduled_event_opens_the_gate(judged):
    r = go(judged, data(day="2027-01-08"), datetime(2027, 1, 8, 13, 31, tzinfo=timezone.utc))
    assert "event: Dec jobs report" in r["reasons"]


def test_new_fed_item_opens_even_if_posted_late(judged):
    late = data()["fed_items"] + [["g2", "2026-12-23T15:00:00+00:00", "Late-posted speech"]]
    assert go(judged, data(fed_items=late), T0 + timedelta(hours=3))["reasons"] == ["Fed: Late-posted speech"]


def test_wide_story_opens_once(judged):
    def press(h, n, title="Fed Hammack signals more rate hikes in 2027"):
        return [(T0 + timedelta(hours=h, minutes=i), f"{title} v{i}", f"outlet{i}") for i in range(n)]
    later = T0 + timedelta(hours=3)
    assert go(judged, data(press=press(1, 4)), later)["gate"] == "unchanged"
    assert go(judged, data(press=press(1, 5, "Gold slips to a low as yields climb")), later)["gate"] == "unchanged"
    r = go(judged, data(press=press(1, 5)), later)
    assert r["gate"] == "judge"
    fl.judge(judged, r["run"], now=later)
    assert go(judged, data(press=press(4, 6)), T0 + timedelta(hours=6))["gate"] == "unchanged"


def test_failed_or_stale_input_is_never_unchanged(judged):
    later = T0 + timedelta(hours=3)
    assert go(judged, data(errors=["feed down"]), later)["gate"] == "incomplete"
    assert go(judged, data(day="2026-12-10"), later)["gate"] == "incomplete"
    d = data()
    del d["markets"][JAN]
    assert go(judged, d, later)["gate"] == "incomplete"


def test_judge_rules(con):
    rid = go(con, data())["run"]
    with pytest.raises(fl.LedgerError, match="reason"):
        fl.judge(con, rid, JAN, 80, now=T0)
    with pytest.raises(fl.LedgerError, match="stale"):
        fl.judge(con, rid, JAN, now=T0 + timedelta(hours=3))
    fl.judge(con, rid, JAN, 80, "r", "f", now=T0)
    with pytest.raises(fl.LedgerError, match="already"):
        fl.judge(con, rid, JAN, now=T0)
    assert len(fl.judge(con, rid, now=T0)) == len(fl.QUESTIONS) - 1


def test_judge_refuses_a_question_that_closed_after_the_run(con):
    d = data()
    d["markets"][U3] = market(U3, close="2026-12-24T00:30:00Z")
    rid = go(con, d)["run"]
    with pytest.raises(fl.LedgerError, match="closed"):
        fl.judge(con, rid, U3, now=T0 + timedelta(hours=1))


def test_resolution_and_brier(con):
    rid = go(con, data(odds={U3: .7}))["run"]
    fl.judge(con, rid, U3, 90, "r", "f", now=T0)
    fl.judge(con, rid, now=T0)
    d = data()
    d["markets"][U3] = market(U3, .99, "yes", "2026-12-24T01:00:00Z")
    r = go(con, d, T0 + timedelta(hours=3))
    assert r["resolved"] == {U3: 1}
    rep = fl.report(con)
    assert rep["scored_questions"] == 1
    assert (rep["mean_baseline_brier"], rep["mean_override_brier"]) == (0.09, 0.01)


def test_closed_market_without_result_is_reported_after_grace(judged):
    d = data(day="2027-01-12")
    d["markets"][U3] = market(U3, close="2027-01-08T13:29:00Z")
    r = go(judged, d, datetime(2027, 1, 12, tzinfo=timezone.utc))
    assert any("no result" in e for e in r["errors"])


def test_baseline_falls_back_to_last_trade_on_a_wide_or_empty_book():
    m = market(JAN, .5)
    assert fl.baseline(m) == 50
    assert fl.baseline(m | {"yes_ask_dollars": "0.90"}) == 50
    assert fl.baseline(m | {"yes_bid_dollars": "0", "last_price_dollars": "0"}) is None


def test_collect_reports_a_failed_loader_as_an_error(monkeypatch, tmp_path):
    db = tmp_path / "gm.db"
    real = fl.gm.init_db
    monkeypatch.setattr(fl.gm, "init_db", lambda: real(db))
    monkeypatch.setattr(fl.gm, "load_us_macro", lambda con, **kw: {"failed": []})
    monkeypatch.setattr(fl.gm, "load_fed", lambda con: {"failed": ["FRED T5YIE: timeout"]})
    monkeypatch.setattr(fl.gm, "load_treasury_par", lambda con: {"failed": []})
    monkeypatch.setattr(fl.gm, "_kalshi_fetch", lambda event: [market(JAN)])
    monkeypatch.setattr(fl, "_feed", lambda url: ([], None))
    assert fl.collect([JAN], T0, T0)["errors"] == ["FRED T5YIE: timeout"]


def test_no_prices_is_incomplete_even_with_news(con):
    assert go(con, data(markets={}))["gate"] == "incomplete"


def test_kalshi_fetch_retries_once(monkeypatch):
    calls = []
    def flaky(event):
        calls.append(event)
        if len(calls) == 1:
            raise OSError("reset")
        return [market(JAN)]
    monkeypatch.setattr(fl.gm, "_kalshi_fetch", flaky)
    monkeypatch.setattr(fl.time, "sleep", lambda s: None)
    assert fl._markets("E")[1] is None and len(calls) == 2
