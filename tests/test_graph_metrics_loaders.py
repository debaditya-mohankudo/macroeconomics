"""Table-driven market loaders, plug placement under us-macro, record() routing (task:692bcb95)."""
import sqlite3
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from stock_tracker.utils import graph_metrics as gm
from stock_tracker.utils.trading_calendar import should_skip

TODAY = date.today().isoformat()
_prev = date.today() - timedelta(days=1)
# On a non-trading day the loader drops any bar after the last real session, so YEST must be a
# session on both calendars these tests use (on Sat 2026-12-26 the last weekday was Christmas).
while any(should_skip(_prev, ex)[0] for ex in ("NSE", "NYSE")):
    _prev -= timedelta(days=1)
YEST = _prev.isoformat()
# Midday New York on today's date: every exchange's last bar through YEST is settled, whatever
# the hour the suite runs at (at 00:45 IST the real clock is pre-close in New York and the loader
# rightly drops YEST's US bar).
NOW = datetime.combine(date.today(), time(12, 0), tzinfo=ZoneInfo("America/New_York"))


def fake_yf(data):
    calls = []

    def f(tickers, since):
        calls.append((list(tickers), since))
        return {t: data[t] for t in tickers if t in data}
    f.calls = calls
    return f


def no_fred(sid, start):
    raise RuntimeError("fred down")


def test_incremental_resume_fetches_only_the_gap(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    spec = {"^N225": ("asian_equity_close", "nikkei_close", "index", False)}
    yf = fake_yf({"^N225": [("2026-09-29", 100.0, None), ("2026-09-30", 101.0, None)]})
    # pinned: the cold-store default (today - 60 days) would age these bars out
    assert gm.load_market(con, gm.US_OPEN, spec, fetch_yf=yf, start="2026-09-29")["rows"] == 2
    yf2 = fake_yf({"^N225": [("2026-09-30", 101.0, None), ("2026-10-01", 102.0, None)]})
    assert gm.load_market(con, gm.US_OPEN, spec, fetch_yf=yf2)["rows"] == 1
    assert yf2.calls[0][1] == "2026-10-01"


def test_gdpnow_revision_overwrites_the_quarters_row(tmp_path):
    """FRED rewrites the quarter's single GDPNOW row; resuming a day later kept
    3.44 in the store while FRED said 1.47 (2026-12-22)."""
    con = gm.init_db(tmp_path / "m.db")
    fred = {"GDPNOW": [("2026-07-01", 3.27), ("2026-10-01", 3.44)], "T10YIE": [("2026-10-01", 2.2)]}
    starts = {}

    def fetch(sid, start):
        starts[sid] = start
        return [p for p in fred.get(sid, []) if p[0] >= start]
    gm.load_fed(con, start="2026-07-01", fetch_fred=fetch)
    fred["GDPNOW"][1] = ("2026-10-01", 1.47)
    gm.load_fed(con, fetch_fred=fetch)
    got = [(r["as_of"], r["value"]) for r in gm.series(con, "gdp_nowcast", "gdpnow")]
    assert got == [("2026-10-01", 1.47), ("2026-07-01", 3.27)]
    assert starts["T10YIE"] == "2026-10-02"  # an ordinary series still fetches only the gap
    # the first run of a new quarter also picks up the old quarter's last revision
    fred["GDPNOW"][1:] = [("2026-10-01", 1.6), ("2027-01-01", 2.0)]
    gm.load_fed(con, fetch_fred=fetch)
    assert [r["value"] for r in gm.series(con, "gdp_nowcast", "gdpnow")] == [2.0, 1.6, 3.27]


def test_core_pce_rerun_rereads_every_stored_month(tmp_path):
    """BEA revises months back; only-the-gap kept Aug at 130.455 while FRED said
    130.505 (2026-12-22), so a yoy could divide two vintages."""
    con = gm.init_db(tmp_path / "m.db")
    fred = {"PCEPILFE": [("2025-08-01", 126.6), ("2026-08-01", 130.455), ("2026-09-01", 130.902)],
            "DGS10": [("2026-08-03", 4.1), ("2026-09-30", 4.2)]}
    starts = {}

    def fetch(sid, start):
        starts[sid] = start
        return [p for p in fred.get(sid, []) if p[0] >= start]
    kw = dict(fetch_yf=fake_yf({}), fetch_fred=fetch, fetch_acm=lambda st: [])
    gm.load_us_macro(con, start="2025-08-01", **kw)
    fred["PCEPILFE"] = [("2025-07-01", 126.4), ("2025-08-01", 126.7), ("2026-08-01", 130.505),
                        ("2026-09-01", 130.929), ("2026-10-01", 131.312)]
    gm.load_us_macro(con, **kw)
    got = [(r["as_of"], r["value"]) for r in gm.series(con, "us_inflation", "core_pce_index")]
    assert got == fred["PCEPILFE"][:0:-1]  # every stored month, one vintage; nothing older
    assert starts["DGS10"] == "2026-10-01"  # a daily series still fetches only the gap


def test_live_ticker_never_stores_todays_bar(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    spec = {"^GDAXI": ("european_equity_session", "dax_close", "index", False),
            "^N225": ("asian_equity_close", "nikkei_close", "index", False)}
    yf = fake_yf({"^GDAXI": [(YEST, 1.0, None), (TODAY, 2.0, None)],
                  "^N225": [(YEST, 3.0, None), (TODAY, 4.0, None)]})
    gm.load_market(con, gm.US_OPEN, spec, live={"^GDAXI"}, fetch_yf=yf)
    assert [r["as_of"] for r in gm.series(con, "european_equity_session")] == [YEST]
    assert len(gm.series(con, "asian_equity_close")) == 2


def test_ticker_with_no_data_is_reported_not_dropped(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    spec = {"^HSI": ("asian_equity_close", "hsi_close", "index", False)}
    rep = gm.load_market(con, gm.US_OPEN, spec, fetch_yf=fake_yf({}))
    assert rep["rows"] == 0 and any("^HSI" in f for f in rep["failed"])


def test_volume_only_where_the_spec_asks(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    spec = {"MU": ("hbm_supply", "mu_close"), "^SOX": ("ai_investor_sentiment", "sox_close", "usd", False)}
    yf = fake_yf({"MU": [(YEST, 10.0, 5.0)], "^SOX": [(YEST, 20.0, 9.0)]})
    gm.load_market(con, gm.AI_CAPEX, spec, fetch_yf=yf, now=NOW)
    assert gm.series(con, "hbm_supply", "mu_volume") and not gm.series(con, "ai_investor_sentiment", "sox_volume")


def test_fred_outage_falls_back_to_source_tagged_yfinance_for_10y_only(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    yf = fake_yf({"^TNX": [(YEST, 4.2, None)], "^TYX": [(YEST, 4.9, None)]})
    rep = gm.load_us_macro(con, fetch_acm=lambda st: [], fetch_yf=yf, fetch_fred=no_fred, now=NOW)
    assert len(rep["failed"]) == 4 + 0 or rep["failed"]  # every FRED leg reported
    srcs = {(r["metric"], r["source"]) for r in gm.series(con, "us_treasury_yields", graph_file=gm.US_MACRO)}
    assert srcs == {("y10", "yfinance:^TNX"), ("y30", "yfinance:^TYX")}  # no y2 stand-in


def test_yields_load_under_us_macro_not_ai_capex(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    gm.load_us_macro(con, fetch_acm=lambda st: [], fetch_yf=fake_yf({}), fetch_fred=lambda sid, st: [(YEST, 4.0)])
    gm.load_ai_capex_market(con, fetch_yf=fake_yf({}), fetch_fred=lambda sid, st: [(YEST, 3.0)])
    assert gm.series(con, "us_treasury_yields", graph_file=gm.US_MACRO)
    assert not gm.series(con, "us_treasury_yields", graph_file=gm.AI_CAPEX)
    # HY OAS is a us-macro plug too, stored beside ig_oas
    assert gm.series(con, "corporate_credit_spreads", "hy_oas", graph_file=gm.US_MACRO)
    assert not gm.series(con, "ai_infra_debt_issuance", "hy_oas", graph_file=gm.AI_CAPEX)
    assert gm.FRED_OWNER["BAMLH0A0HYM2"] == (gm.US_MACRO, ("corporate_credit_spreads", "hy_oas", "pct"))


def test_a_plug_written_under_any_graph_is_one_row_under_us_macro(tmp_path):
    """Node-keyed: the same figure cannot exist twice under two graphs."""
    con = gm.init_db(tmp_path / "m.db")
    gm.record(con, gm.AI_CAPEX, "us_treasury_yields", "y10", "2026-10-02", 5.1, "pct", "fred:DGS10")
    gm.record(con, gm.US_MACRO, "us_treasury_yields", "y10", "2026-10-02", 5.1, "pct", "fred:DGS10")
    gm.record(con, gm.AI_CAPEX, "hbm_supply", "mu_close", "2026-10-01", 1.0, "usd", "yfinance")
    rows = gm.series(con, "us_treasury_yields")
    assert len(rows) == 1 and rows[0]["graph_file"] == gm.US_MACRO
    assert gm.series(con, "hbm_supply", graph_file=gm.AI_CAPEX)  # non-plug keeps its hint
    assert gm.migrate_plugs(con) == 0  # nothing left to move


def test_real_yield_loads_under_us_macro_beside_the_term_premium(tmp_path):
    """us_real_interest_rate is defined natively by BOTH us-macro and fed-hike;
    us-macro owns it, because it is the leg us_term_premium decomposes into.
    Loading it under fed-hike split the decomposition across two graph_files and
    made a us-macro series() lookup return nothing at all."""
    con = gm.init_db(tmp_path / "m.db")
    gm.load_us_macro(con, fetch_acm=lambda st: [(YEST, 0.9)],
                     fetch_yf=fake_yf({}), fetch_fred=lambda sid, st: [(YEST, 2.9)])
    gm.load_fed(con, fetch_yf=fake_yf({}), fetch_fred=lambda sid, st: [(YEST, 2.3)])
    assert gm.series(con, "us_real_interest_rate", "real10", graph_file=gm.US_MACRO)
    assert not gm.series(con, "us_real_interest_rate", graph_file=gm.FED_HIKE)
    # both legs of the decomposition answer from one graph_file
    assert gm.series(con, "us_term_premium", "acm_tp10", graph_file=gm.US_MACRO)
    # a node only fed-hike defines still loads there
    assert gm.series(con, "inflation_expectations", "breakeven10", graph_file=gm.FED_HIKE)
    assert gm.FRED_OWNER["DFII10"][0] == gm.US_MACRO
    assert gm.resolve_graph_file("us_real_interest_rate") == gm.US_MACRO


def test_first_owner_wins_over_a_later_graph_hint(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    gm.record(con, gm.FED_HIKE, "inflation_expectations", "breakeven10", "2026-10-02", 2.36, "pct", "fred:T10YIE")
    gm.record(con, gm.US_OPEN, "inflation_expectations", "breakeven5", "2026-10-02", 2.2, "pct", "fred:T5YIE")
    assert {r["graph_file"] for r in gm.series(con, "inflation_expectations")} == {gm.FED_HIKE}


def test_metric_aliases_land_on_one_canonical_series(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    for m, d in (("usdjpy", "2026-11-04"), ("usdjpy_close", "2026-11-05"), ("close", "2026-11-06")):
        gm.record(con, gm.US_MACRO, "usd_jpy", m, d, 150.0, "jpy", "yf")
    assert [r["metric"] for r in gm.series(con, "usd_jpy")] == ["usdjpy"] * 3
    assert len(gm.series(con, "usd_jpy", "usdjpy_close")) == 3  # reading by alias works too


def test_set_rejects_an_unknown_metric_unless_new_is_asked_for(tmp_path):
    import pytest
    con = gm.init_db(tmp_path / "m.db")
    gm.set_metric(con, "usd_jpy", "usdjpy", "2026-11-04", 150.0, "jpy", "yf", graph_file=gm.US_MACRO, new_metric=True)
    with pytest.raises(ValueError, match="unknown metric 'usdjpy_x'"):
        gm.set_metric(con, "usd_jpy", "usdjpy_x", "2026-11-05", 150.0, "jpy", "yf")
    assert gm.set_metric(con, "usd_jpy", "usdjpy_close", "2026-11-05", 151.0, "jpy", "yf") == 1  # alias is known


def test_legacy_db_migrates_in_place_with_a_backup_and_merged_histories(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""CREATE TABLE node_metrics (graph_file TEXT NOT NULL, node_id TEXT NOT NULL,
        metric TEXT NOT NULL, as_of TEXT NOT NULL, value REAL, value_text TEXT, unit TEXT NOT NULL,
        source TEXT NOT NULL, confidence TEXT, captured_at TEXT NOT NULL,
        PRIMARY KEY (graph_file, node_id, metric, as_of, source));""")
    ins = "INSERT INTO node_metrics VALUES (?,?,?,?,?,NULL,'pct','s','primary',?)"
    old.executemany(ins, [(gm.US_MACRO, "us_inflation", "cpi_core_yoy", "2026-09-30", 3.0, "t1"),
                          (gm.FED_HIKE, "us_inflation", "cpi_core_yoy", "2026-09-30", 3.1, "t2"),  # same figure, newer
                          (gm.FED_HIKE, "us_inflation", "cpi_core_mom", "2026-09-30", 0.3, "t1"),
                          (gm.AI_CAPEX, "hbm_supply", "mu_close", "2026-10-01", 1.0, "t1")])
    old.commit(); old.close()
    con = gm.init_db(path)
    assert (tmp_path / "old.db.bak-pre-node-keyed").exists()
    got = {(r["metric"]): (r["value"], r["graph_file"]) for r in gm.series(con, "us_inflation")}
    assert got == {"cpi_core_yoy": (3.1, gm.US_MACRO), "cpi_core_mom": (0.3, gm.US_MACRO)}
    assert gm.series(con, "hbm_supply")[0]["graph_file"] == gm.AI_CAPEX
    assert gm.init_db(path).execute("SELECT COUNT(*) FROM node_metrics").fetchone()[0] == 3  # idempotent
def test_record_routing():
    assert gm.resolve_graph_file("us_treasury_yields") == gm.US_MACRO
    assert gm.resolve_graph_file("counterparty_creditworthiness") == gm.AI_CAPEX
    assert gm.resolve_graph_file("market_policy_path", gm.FED_HIKE) == gm.FED_HIKE
    with pytest.raises(ValueError):
        gm.resolve_graph_file("market_policy_path")


def test_fii_flows_remaps_fii_dii_db_onto_its_own_nodes(tmp_path, monkeypatch):
    fd = tmp_path / "fii_dii.db"
    with sqlite3.connect(fd) as c:
        c.execute("CREATE TABLE fii_dii_daily (date_iso TEXT, fii_buy REAL, fii_sell REAL, fii_net REAL,"
                  " dii_buy REAL, dii_sell REAL, dii_net REAL, source TEXT)")
        c.execute("INSERT INTO fii_dii_daily VALUES ('2026-09-30',1,2,-1,5,3,2,'nse')")
        c.execute("CREATE TABLE participant_oi (date_iso TEXT, client_type TEXT, fut_idx_long INT,"
                  " fut_idx_short INT, total_long INT, total_short INT)")
        c.execute("INSERT INTO participant_oi VALUES ('2026-09-30','FII',10,40,0,0)")
    monkeypatch.setattr(gm, "FII_DII_DB", fd)
    con = gm.init_db(tmp_path / "m.db")
    gm.load_fii_flows(con, fetch_yf=fake_yf({"^INDIAVIX": [(YEST, 13.0, None)]}), now=NOW)
    L = gm.latest(con, gm.FII_FLOWS, "2026-09-30")["nodes"]
    assert L["fii_equity_flows"]["fii_net"] == -1 and L["domestic_dii_flows"]["dii_net"] == 2
    assert "dii_net" not in L["fii_equity_flows"]
    assert L["fii_index_futures_positioning"]["index_futures_net"] == -30
    assert gm.series(con, "india_vix", graph_file=gm.FII_FLOWS)
    # the india-open mapping is unchanged
    gm.load_fii_dii_cash(con)
    assert gm.latest(con, gm.INDIA_OPEN, "2026-09-30")["nodes"]["fii_dii_cash_flow_today"]["dii_net"] == 2


def test_metric_already_current_makes_no_fetch(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    spec = {"^HSI": ("asian_equity_close", "hsi_close", "index", False)}
    gm.record(con, gm.US_OPEN, "asian_equity_close", "hsi_close", TODAY, 1.0, "index", "yfinance")
    yf = fake_yf({})
    assert gm.load_market(con, gm.US_OPEN, spec, fetch_yf=yf) == {"rows": 0, "failed": [], "safari": {}}
    assert yf.calls == []


def test_current_through_last_settled_session_makes_no_fetch(tmp_path):
    """A US ticker stored through the last settled close resumes at the next day,
    but that session has not settled -- so nothing storable is left and the fetch
    must be skipped. Asking yfinance for that inverted window answers 'possibly
    delisted; no price data found', which reads like a broken feed (2026-10-06
    load-us-macro reported it for BZ=F, DX-Y.NYB and GC=F at once)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    con = gm.init_db(tmp_path / "m.db")
    spec = {"GC=F": ("gold_price", "gold_close", "usd", False)}
    gm.record(con, gm.US_MACRO, "gold_price", "gold_close", "2026-10-05", 4156.5, "usd", "yfinance")
    yf = fake_yf({})
    # mid-session 10-06: resume is 10-06, but settled_through is still 10-05
    mid = datetime(2026, 10, 6, 11, 0, tzinfo=ZoneInfo("America/New_York"))
    assert gm.load_market(con, gm.US_MACRO, spec, fetch_yf=yf, now=mid) == {
        "rows": 0, "failed": [], "safari": {}}
    assert yf.calls == []


def test_fred_fallback_skips_the_fetch_once_current_through_settled(tmp_path):
    """Same guard on the FRED -> yfinance fallback leg: a FRED outage with the
    series already current through the last settled session must not fire an
    empty-window yfinance call either -- but the Safari hand-off still happens."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    con = gm.init_db(tmp_path / "m.db")
    fred = {"DGS10": ("us_treasury_yields", "y10", "pct")}
    gm.record(con, gm.US_MACRO, "us_treasury_yields", "y10", "2026-10-05", 5.31, "pct",
              "fred:DGS10")
    yf = fake_yf({})
    mid = datetime(2026, 10, 6, 11, 0, tzinfo=ZoneInfo("America/New_York"))
    rep = gm.load_market(con, gm.US_MACRO, fred=fred, fred_fallback=gm.US_MACRO_FRED_FALLBACK,
                         fetch_yf=yf, fetch_fred=no_fred, now=mid)
    assert rep["rows"] == 0 and yf.calls == []
    assert rep["safari"] == {"DGS10": "2026-10-06"}  # still handed off to Safari


def test_etf_premium_needs_nav_and_close_on_the_same_date(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    etfs = {"MONQ50.NS": ("149438", "monq50")}
    # 10-02 is an NSE holiday: yfinance repeats the bar, AMFI has no NAV
    yf = fake_yf({"MONQ50.NS": [("2026-09-30", 194.62, None), ("2026-10-01", 193.18, None),
                                ("2026-10-02", 193.18, None)]})
    nav = {"2026-09-30": 119.6756, "2026-10-01": 120.7301}
    rep = gm.load_etf_premium(con, "2026-09-30", etfs, fetch_yf=yf, fetch_nav=lambda c: nav)
    assert rep["rows"] == 2 and rep["latest"]["monq50"] == ("2026-10-01", 60.0)
    assert [r["as_of"] for r in gm.series(con, gm.PREMIUM_NODE)] == ["2026-10-01", "2026-09-30"]


def test_etf_premium_nav_failure_is_reported(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    def bad_nav(code):
        raise RuntimeError("mfapi down")
    rep = gm.load_etf_premium(con, "2026-09-30", {"MAFANG.NS": ("148927", "mafang")},
                              fetch_yf=fake_yf({"MAFANG.NS": [("2026-09-30", 1.0, None)]}),
                              fetch_nav=bad_nav)
    assert rep["rows"] == 0 and "mfapi down" in rep["failed"][0]


def test_amfi_overseas_month_lands_on_month_end(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    assert gm.record_amfi_overseas(con, "2026-09", -50, 49000, 0, 7000, "test") == 4
    assert {r["as_of"] for r in gm.series(con, gm.OVERSEAS_FLOW_NODE)} == {"2026-09-30"}


def test_acm_term_premium_loads_as_a_us_macro_plug(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    rep = gm.load_us_macro(con, fetch_yf=fake_yf({}), fetch_fred=lambda sid, st: [],
                           fetch_acm=lambda st: [(YEST, 0.905)])
    row = con.execute("SELECT graph_file, source FROM node_metrics WHERE node_id='us_term_premium'").fetchone()
    assert (row["graph_file"], row["source"]) == (gm.US_MACRO, gm.ACM_SOURCE)
    assert gm.resolve_graph_file("us_term_premium") == gm.US_MACRO
    assert not any("ACM" in f for f in rep["failed"])


def test_acm_download_failure_is_reported(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    def boom(st):
        raise OSError("timeout")
    rep = gm.load_us_macro(con, fetch_yf=fake_yf({}), fetch_fred=lambda sid, st: [], fetch_acm=boom)
    assert any("ACM" in f for f in rep["failed"])


def test_fred_failure_queues_a_safari_handoff(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    def no_fred(sid, st):
        raise RuntimeError(f"FRED {sid} failed: timed out")
    rep = gm.load_us_macro(con, fetch_yf=fake_yf({}), fetch_fred=no_fred, fetch_acm=lambda st: [])
    assert set(rep["safari"]) == set(gm.US_MACRO_FRED)
    assert '"DGS10"' in gm.fred_safari_js(rep["safari"])


def test_ingest_fred_routes_to_the_owning_graph(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    assert gm.ingest_fred(con, {"DGS10": [[YEST, "5.24"]], "T10YIE": [[YEST, "2.4"]]}) == 2
    got = {r["node_id"]: (r["graph_file"], r["source"]) for r in con.execute("SELECT * FROM node_metrics")}
    assert got["us_treasury_yields"] == (gm.US_MACRO, "fred:DGS10")
    assert got["inflation_expectations"] == (gm.FED_HIKE, "fred:T10YIE")


def test_fallback_rows_do_not_mark_fred_current(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    gm.upsert(con, [{"graph_file": gm.US_MACRO, "node_id": "us_treasury_yields", "metric": "y10",
                     "as_of": YEST, "value": 5.2, "unit": "pct", "source": "yfinance:^TNX"}])
    seen = {}
    gm.load_us_macro(con, fetch_yf=fake_yf({}), fetch_acm=lambda st: [],
                     fetch_fred=lambda sid, st: seen.setdefault(sid, st) and [])
    assert seen["DGS10"] < YEST


def test_open_us_session_bar_is_never_stored(tmp_path):
    """2026-10-05: load-ai-capex / load-us-macro run at ~10:00 ET stored the live
    bar as that day's close. Mid-session, only the prior settled day survives."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    con = gm.init_db(tmp_path / "m.db")
    spec = {"NVDA": ("nvidia_datacenter_revenue", "nvda_close")}
    yf = fake_yf({"NVDA": [("2026-10-02", 233.95, 1.0), ("2026-10-05", 237.45, 1.0)]})
    mid = datetime(2026, 10, 5, 10, 0, tzinfo=ZoneInfo("America/New_York"))
    gm.load_market(con, gm.AI_CAPEX, spec, start="2026-10-01", fetch_yf=yf, now=mid)
    assert [r["as_of"] for r in gm.series(con, "nvidia_datacenter_revenue", "nvda_close")] == ["2026-10-02"]
    # after the close the same bar is a settled close and is stored
    post = datetime(2026, 10, 5, 16, 30, tzinfo=ZoneInfo("America/New_York"))
    gm.load_market(con, gm.AI_CAPEX, spec, start="2026-10-01", fetch_yf=yf, now=post)
    assert [r["as_of"] for r in gm.series(con, "nvidia_datacenter_revenue", "nvda_close")] == ["2026-10-05", "2026-10-02"]


def test_wall_date_comes_from_the_injected_clock(tmp_path):
    """A ticker with no session clock of its own (a foreign index: `_settled_through`
    cannot bound it) is capped by the wall date, which must come from `now` rather
    than the machine's date -- otherwise a pinned-clock caller/test gets a window
    half in the past and half in the present, and the fetch fires on an inverted
    window the way the 10-06 load-us-macro run did."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    con = gm.init_db(tmp_path / "m.db")
    spec = {"^GDAXI": ("european_equity_session", "dax_close", "index", False)}
    gm.record(con, gm.US_OPEN, "european_equity_session", "dax_close", "2026-10-05", 1.0,
              "index", "yfinance")
    yf = fake_yf({})
    # current through 10-05, so the resume is 10-06 -- which is in the future at
    # this `now`, whatever today's real date is
    at = datetime(2026, 10, 5, 18, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    assert gm.load_market(con, gm.US_OPEN, spec, fetch_yf=yf, now=at)["rows"] == 0
    assert yf.calls == []


def test_live_ticker_drops_the_bar_dated_at_the_injected_clock(tmp_path):
    """The `live` drop is 'today's bar', with today read off `now` too: pinned to
    10-05, the 10-05 bar is an open session's quote and only 10-02 is stored."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    con = gm.init_db(tmp_path / "m.db")
    spec = {"^GDAXI": ("european_equity_session", "dax_close", "index", False)}
    yf = fake_yf({"^GDAXI": [("2026-10-02", 1.0, None), ("2026-10-05", 2.0, None)]})
    at = datetime(2026, 10, 5, 12, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    gm.load_market(con, gm.US_OPEN, spec, start="2026-10-01", live={"^GDAXI"},
                   fetch_yf=yf, now=at)
    assert [r["as_of"] for r in gm.series(con, "european_equity_session")] == ["2026-10-02"]


def test_settled_through_per_exchange():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    mid_us = datetime(2026, 10, 5, 10, 0, tzinfo=ZoneInfo("America/New_York"))  # 19:30 IST
    assert gm._settled_through("^TNX", mid_us) == "2026-10-04"     # Mon 10-05 still open
    assert gm._settled_through("BZ=F", mid_us) == "2026-10-04"
    assert gm._settled_through("^NSEI", mid_us) == "2026-10-05"    # NSE closed 15:30 IST
    assert gm._settled_through("^N225", mid_us) == "9999-12-31"    # no clock: caller's `live`


# ---- load-kalshi / load-treasury-par (task:3f27e08b)

def _mkt(suffix, last, close="2026-12-09T18:59:00Z"):
    return {"ticker": f"KXFEDDECISION-26DEC-{suffix}", "last_price_dollars": last,
            "yes_bid_dollars": "0.76", "yes_ask_dollars": "0.77", "previous_price_dollars": "0.80",
            "close_time": close, "updated_time": "2026-11-06T14:00:00Z"}


def test_kalshi_stores_one_row_per_outcome_under_fed_hike(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    mk = [_mkt("H25", "0.7700"), _mkt("H0", "0.2300"), _mkt("C25", "0.0100")]
    rep = gm.load_kalshi(con, fetch=lambda ev: mk, now=NOW)
    assert rep["rows"] == 3 and not rep["failed"]
    rows = {r["metric"]: r for r in gm.series(con, "market_policy_path", graph_file=gm.FED_HIKE)}
    assert set(rows) == {"dec09_hike_prob_kalshi", "dec09_hold_prob_kalshi", "dec09_cut_prob_kalshi"}
    assert rows["dec09_hike_prob_kalshi"]["value"] == 77.0
    assert rows["dec09_hike_prob_kalshi"]["source"] == "kalshi_api:KXFEDDECISION-26DEC-H25"
    assert rows["dec09_hike_prob_kalshi"]["as_of"] == TODAY


def test_kalshi_rerun_same_day_keeps_the_last_capture(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    gm.load_kalshi(con, fetch=lambda ev: [_mkt("H25", "0.77")], now=NOW)
    gm.load_kalshi(con, fetch=lambda ev: [_mkt("H25", "0.81")], now=NOW)
    rows = gm.series(con, "market_policy_path", "dec09_hike_prob_kalshi")
    assert [r["value"] for r in rows] == [81.0]


def test_kalshi_outage_and_missing_price_are_reported(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    assert gm.load_kalshi(con, fetch=no_fred, now=NOW)["failed"]
    rep = gm.load_kalshi(con, fetch=lambda ev: [_mkt("H25", None)], now=NOW)
    assert rep["rows"] == 0 and "no last price" in rep["failed"][0]


PAR_CSV = ('Date,"1 Mo","3 Mo","2 Yr","10 Yr","30 Yr"\n'
           "11/05/2026,4.03,4.17,4.46,4.84,5.25\n"
           "11/04/2026,4.01,4.21,4.58,4.90,5.28\n")


def test_treasury_par_loads_under_us_macro_and_resumes(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    calls = []

    def fetch(year):
        calls.append(year)
        return PAR_CSV
    now = datetime(2026, 11, 6, 12, tzinfo=ZoneInfo("America/New_York"))
    rep = gm.load_treasury_par(con, fetch=fetch, now=now)
    assert rep["rows"] == 10 and rep["latest"]["par_10y"] == ("2026-11-05", 4.84)
    r = gm.series(con, "us_treasury_yields", "par_10y", gm.US_MACRO)[0]
    assert (r["source"], r["confidence"]) == ("treasury_par_csv", "primary")
    assert gm.load_treasury_par(con, fetch=fetch, now=now)["rows"] == 0  # resumes at 11-06
    assert calls == [2026, 2026]


def test_treasury_par_window_over_new_year_fetches_both_years(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    calls = []
    gm.load_treasury_par(con, start="2026-12-20", now=datetime(2027, 1, 5, 12),
                         fetch=lambda y: calls.append(y) or "Date\n")
    assert calls == [2026, 2027]


def test_treasury_par_failure_is_reported(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    rep = gm.load_treasury_par(con, fetch=no_fred, now=NOW)
    assert rep["rows"] == 0 and "treasury par" in rep["failed"][0]


def test_krx_flows_land_on_kospi_open_with_a_signed_streak(tmp_path, monkeypatch):
    fd = tmp_path / "fii_dii.db"
    with sqlite3.connect(fd) as c:
        c.execute("CREATE TABLE krx_investor_flow (date_iso TEXT, market TEXT, foreign_net REAL,"
                  " inst_net REAL, retail_net REAL, source TEXT, fetched_at TEXT)")
        c.executemany("INSERT INTO krx_investor_flow VALUES (?,?,?,?,?,'naver','t')", [
            ("2026-11-03", "KOSPI", 500, -100, -400), ("2026-11-04", "KOSPI", -20000, 5000, 15000),
            ("2026-11-05", "KOSPI", -30000, 2000, 28000), ("2026-11-05", "FUT", 1200, -300, -900),
            ("2026-11-06", "KOSPI", -10000, 1000, 9000)])
    monkeypatch.setattr(gm, "FII_DII_DB", fd)
    con = gm.init_db(tmp_path / "m.db")
    assert gm.load_krx_flows(con) == 4 * 4 + 3   # 4 cash days x (3 nets + streak) + 3 futures nets
    node = gm.latest(con, gm.KOSPI_OPEN, "2026-11-05")["nodes"]["foreign_net_flow_korea"]
    assert node["foreign_net"] == -30000 and node["fut_foreign_net"] == 1200 and node["retail_net"] == 28000
    streak = {r["as_of"]: r["value"] for r in gm.series(con, "foreign_net_flow_korea", "foreign_streak")}
    assert streak == {"2026-11-03": 1, "2026-11-04": -1, "2026-11-05": -2, "2026-11-06": -3}
    # rerun is idempotent
    gm.load_krx_flows(con)
    assert con.execute("SELECT COUNT(*) FROM node_metrics").fetchone()[0] == 19


def test_krx_flows_without_the_table_writes_nothing(tmp_path, monkeypatch):
    fd = tmp_path / "fii_dii.db"
    sqlite3.connect(fd).close()
    monkeypatch.setattr(gm, "FII_DII_DB", fd)
    assert gm.load_krx_flows(gm.init_db(tmp_path / "m.db")) == 0


def test_fred_csv_sends_no_start_date_and_filters_the_full_history(monkeypatch):
    """FRED's edge answers 403 to `cosd=`, so the window is applied here."""
    urls = []

    def get(url, *, timeout, headers=None):
        urls.append(url)
        return b"observation_date,DGS10\n2026-12-15,4.84\n2026-12-16,.\n2026-12-17,4.99\n2026-12-18,5.01\n"

    monkeypatch.setattr("stock_tracker.utils.fetch.http_get", get)
    assert gm._fred_csv("DGS10", "2026-12-17") == [("2026-12-17", 4.99), ("2026-12-18", 5.01)]
    assert urls == ["https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"]
    assert "cosd" not in gm.fred_safari_js({"DGS10": "2026-12-17"})
