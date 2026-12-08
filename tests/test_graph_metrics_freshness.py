"""graph_metrics.freshness: newest as_of per node/metric vs the last NSE session."""
from datetime import date, timedelta

import pytest

from stock_tracker.utils import graph_metrics as gm

G = "ontology/us-macro-domain.json"


def _row(con, node, metric, as_of, src="fred"):
    gm.upsert(con, [dict(graph_file=G, node_id=node, metric=metric, as_of=as_of, value=1.0,
                         unit="pct", source=src, confidence="primary")])


def test_freshness_flags_only_rows_older_than_last_session(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "us_treasury_yields", "y10", "2026-10-06")
    _row(con, "us_treasury_yields", "y10", "2026-10-05")
    _row(con, "us_treasury_yields", "y2", "2026-10-03")
    # Thu 2026-10-08 pre-open: 10-07 is the last session
    rows = {r["metric"]: r for r in gm.freshness(con, today=date(2026, 10, 8))}
    assert rows["y10"]["as_of"] == "2026-10-06" and rows["y10"]["n_rows"] == 2
    assert rows["y10"]["stale"] and rows["y2"]["stale"]
    assert rows["y10"]["expected"] == "2026-10-07"


def test_freshness_skips_weekend_and_filters_graph(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "dxy", "close", "2026-10-09")
    # Mon 2026-10-12: last session is Fri 10-09
    r = gm.freshness(con, G, today=date(2026, 10, 12))[0]
    assert r["expected"] == "2026-10-09" and not r["stale"]
    assert gm.freshness(con, "other.json", today=date(2026, 10, 12)) == []


def test_freshness_drops_expired_contracts_unless_asked(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    expired = "nifty_2026-10-06_basis"
    expiry_day = "banknifty_2026-10-07_oi_chg"
    live = "midcpnifty_2026-10-27_oi"
    other = "nifty_near_month_basis"
    for metric in (expired, expiry_day, live, other):
        _row(con, "nifty_futures_basis", metric, "2026-10-05")
    names = lambda **kw: {r["metric"] for r in gm.freshness(con, today=date(2026, 10, 8), **kw)}
    assert names() == {expiry_day, live, other}
    assert names(include_expired=True) == {expired, expiry_day, live, other}
    assert [r["metric"] for r in gm.series(con, "nifty_futures_basis", expired)] == [expired]


def _cad(con, node, metric, today=date(2026, 12, 2)):
    return next(r for r in gm.freshness(con, today=today) if r["node_id"] == node and r["metric"] == metric)


def test_weekly_series_overdue_only_after_ten_days(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "comex_futures_positioning", "noncomm_net", "2026-11-24")   # 8 days old
    _row(con, "cftc_usd_positioning", "eur_noncomm_net", "2026-11-20")    # 12 days old
    ok = _cad(con, "comex_futures_positioning", "noncomm_net")
    late = _cad(con, "cftc_usd_positioning", "eur_noncomm_net")
    assert ok["cadence"] == "weekly" and ok["cadence_source"] == "declared" and not ok["stale"]
    assert late["stale"]


def test_monthly_series_overdue_only_after_45_days(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "indian_overseas_fund_demand", "fof_overseas_net_flow", "2026-10-31")  # 32 days
    _row(con, "us_inflation", "cpi_core_yoy", "2026-09-30")                          # 63 days
    assert not _cad(con, "indian_overseas_fund_demand", "fof_overseas_net_flow")["stale"]
    r = _cad(con, "us_inflation", "cpi_core_yoy")
    assert r["cadence"] == "monthly" and r["stale"]


def test_daily_declared_and_event_never_overdue(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "us_treasury_yields", "y10_premarket", "2026-09-01")
    _row(con, "us_treasury_yields", "y10", "2026-11-20")
    assert _cad(con, "us_treasury_yields", "y10_premarket")["cadence"] == "event"
    assert not _cad(con, "us_treasury_yields", "y10_premarket")["stale"]
    assert _cad(con, "us_treasury_yields", "y10")["stale"]  # undeclared, daily rule


def test_undeclared_reported_none_and_inferred_labelled(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "x_node", "lonely", "2026-11-01")
    for d in ("2026-11-24", "2026-11-25", "2026-11-26"):
        _row(con, "x_node", "dailyish", d)
    lone, inf = _cad(con, "x_node", "lonely"), _cad(con, "x_node", "dailyish")
    assert lone["cadence"] is None and lone["cadence_source"] == "none" and lone["stale"]
    assert inf["cadence"] == "daily" and inf["cadence_source"] == "inferred"


def test_override_beats_rules(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "us_jobless_claims", "initial", "2026-11-14")
    assert _cad(con, "us_jobless_claims", "initial")["stale"]
    gm.set_cadence(con, "us_jobless_claims", "initial", "event")
    r = _cad(con, "us_jobless_claims", "initial")
    assert r["cadence"] == "event" and not r["stale"]


def test_retired_series_is_never_stale(tmp_path):
    """A series no loader or run updates any more (the CFTC T-bond rows) is
    declared retired, so it stops showing in every pre-flight's stale list."""
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "us_treasury_yields", "cftc_t_bond_dealer_net", "2026-09-29")
    assert _cad(con, "us_treasury_yields", "cftc_t_bond_dealer_net")["stale"]
    gm.set_cadence(con, "us_treasury_yields", "cftc_t_bond_dealer_net", "retired")
    r = _cad(con, "us_treasury_yields", "cftc_t_bond_dealer_net")
    assert r["cadence"] == "retired" and not r["stale"]


def test_price_metrics_are_daily_ahead_of_node_wide_event_rules(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    for node, metric in (("nvidia_datacenter_revenue", "nvda_close"), ("neocloud_capex", "crwv_volume"),
                         ("equity_issuance_ai", "ant_close")):
        _row(con, node, metric, "2026-11-20")
        r = _cad(con, node, metric)
        assert r["cadence"] == "daily" and r["stale"]


@pytest.mark.parametrize("node,metric,as_of,last_ok", [
    ("us_inflation", "core_pce_index", "2026-10-01", date(2027, 1, 9)),
    ("us_jobs_data", "jolts_openings", "2026-09-01", date(2026, 12, 14)),
    ("us_inflation", "eci_wages_qoq", "2026-09-30", date(2027, 2, 12)),
    ("us_inflation", "eci_wages_qoq", "2026-07-01", date(2027, 2, 12)),   # period-start dating
    ("us_jobless_claims", "initial", "2026-11-14", date(2026, 11, 26)),
    ("us_jobless_claims", "continuing", "2026-11-07", date(2026, 11, 26)),
])
def test_overdue_allows_for_dating_convention_and_lag(node, metric, as_of, last_ok):
    # _overdue, not freshness(): several of these dates fall past the holiday calendar
    cadence = "quarterly" if metric.startswith("eci_") else "weekly" if node == "us_jobless_claims" else "monthly"
    assert not gm._overdue(node, metric, cadence, as_of, last_ok)
    assert gm._overdue(node, metric, cadence, as_of, last_ok + timedelta(days=1))


def test_freshness_applies_quarterly_and_lag_rules(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    _row(con, "us_inflation", "core_pce_index", "2026-10-01")
    _row(con, "us_inflation", "eci_wages_qoq", "2026-09-30")
    _row(con, "us_jobless_claims", "initial", "2026-11-14")
    assert not _cad(con, "us_inflation", "core_pce_index")["stale"]
    eci = _cad(con, "us_inflation", "eci_wages_qoq")
    assert eci["cadence"] == "quarterly" and not eci["stale"]
    # Wed 11-25, the following-but-one Wednesday after Saturday 11-14
    assert not _cad(con, "us_jobless_claims", "initial", today=date(2026, 11, 25))["stale"]


def test_cadence_declared_without_value_and_report_lists_disagreement(tmp_path, capsys):
    db = tmp_path / "m.db"
    con = gm.init_db(db)
    for d in ("2026-11-24", "2026-11-25", "2026-11-26"):
        _row(con, "x_node", "m", d)
    with pytest.raises(ValueError):
        gm.set_cadence(con, "x_node", "typo", "event")
    gm.main(["--db", str(db), "set-cadence", "x_node", "m", "quarterly"])
    assert len(gm.series(con, "x_node")) == 3
    [r] = gm.cadence_disagreements(con, gm.freshness(con, today=date(2026, 12, 2)))
    assert (r["cadence"], r["inferred"]) == ("quarterly", "daily")
    capsys.readouterr()
    gm.main(["--db", str(db), "freshness", "--cadence-report"])
    assert "inferred=daily" in capsys.readouterr().out
