"""load_bhavcopy's two load-bearing rules, and the backfill loop's branching.

graph_metrics.py had no tests. The two rules a 431-session backfill most
depends on being right are which expiry each session's chain/near-month is
taken from, and that derived rows stay separable from the raw ones -- both
asserted here against a synthetic bhavcopy whose shape reproduces the live
trap (a settling same-day expiry sitting next to the real near month).
"""
import csv
from datetime import date
from pathlib import Path

import pytest

from stock_tracker.utils import bhavcopy_backfill as bf
from stock_tracker.utils import graph_metrics as gm

HEADER = ["TradDt", "FinInstrmTp", "TckrSymb", "XpryDt", "StrkPric", "OptnTp",
          "ClsPric", "UndrlygPric", "OpnIntrst"]


def _fut(trad, xpry, close, cash, sym="NIFTY", oi=1000):
    return dict(zip(HEADER, [trad, "IDF", sym, xpry, "", "", close, cash, oi]))


def _opt(trad, xpry, strike, tp, oi):
    return dict(zip(HEADER, [trad, "IDO", "NIFTY", xpry, strike, tp,
                             "10", "25000", oi]))


def _write(tmp_path: Path, rows, trad: str) -> Path:
    # named as NSE names it: load_bhavcopy's `source` comes from path.name
    p = tmp_path / f"BhavCopy_NSE_FO_0_0_0_{trad.replace('-', '')}_F_0000.csv.zip"
    csv_path = tmp_path / "x.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER)
        w.writeheader()
        w.writerows(rows)
    import zipfile
    with zipfile.ZipFile(p, "w") as z:
        z.write(csv_path, arcname="x.csv")
    return p


@pytest.fixture
def con(tmp_path):
    return gm.init_db(tmp_path / "m.db")


def _expiry_day_session(trad="2026-09-29"):
    """A session that IS an expiry day: the 09-29 contract is settling (basis
    -28.4, the live 2026-09-29 figure) while 10-27 carries the real basis."""
    return [
        _fut(trad, "2026-09-29", "24971.6", "25000.0"),   # settling, basis -28.4
        _fut(trad, "2026-10-27", "25149.5", "25000.0"),   # near month, +149.5
        _fut(trad, "2026-11-24", "25200.0", "25000.0"),
        # chain expiring today -- settling, must not be read as positioning
        _opt(trad, trad, "25000", "CE", 500), _opt(trad, trad, "25000", "PE", 100),
        # the forward chain: PCR sums every strike, (787+300)/(1000+400)
        _opt(trad, "2026-10-06", "25000", "CE", 1000),
        _opt(trad, "2026-10-06", "25000", "PE", 787),
        _opt(trad, "2026-10-06", "25500", "CE", 400),
        _opt(trad, "2026-10-06", "24500", "PE", 300),
    ]


def _metrics(con, source=None):
    q = "SELECT metric, value, source FROM node_metrics"
    rows = con.execute(q).fetchall()
    return {r["metric"]: r["value"] for r in rows
            if source is None or r["source"] == source}


# ----------------------------------------------- expiry selection (item 10)

def test_option_chain_takes_nearest_expiry_strictly_after_tradedt(con, tmp_path):
    """On an expiry day min(XpryDt) is the settling chain, not positioning."""
    gm.load_bhavcopy(con, _write(tmp_path, _expiry_day_session(), "2026-09-29"))
    m = _metrics(con)
    assert m["chain_expiry"] == 20261006.0        # not 20260929
    assert m["pcr_oi"] == 0.776                  # the forward chain's PCR


def test_option_chain_falls_back_to_same_day_when_no_forward_expiry(con, tmp_path):
    trad = "2026-09-29"
    rows = [_fut(trad, "2026-10-27", "25100", "25000"),
            _opt(trad, trad, "25000", "CE", 200), _opt(trad, trad, "25000", "PE", 100)]
    gm.load_bhavcopy(con, _write(tmp_path, rows, trad))
    m = _metrics(con)
    assert m["chain_expiry"] == 20260929.0
    assert m["pcr_oi"] == 0.5


def test_weekly_chain_shift_off_tuesday_is_followed_not_assumed(con, tmp_path):
    """Diwali-week weeklies move off the usual Tuesday; selection is by date
    order, not by weekday, so a shifted expiry is picked up unchanged."""
    trad = "2026-11-09"          # Mon; 11-10 is a holiday (Balipratipada)
    rows = [_fut(trad, "2026-11-24", "25100", "25000"),
            _opt(trad, "2026-11-12", "25000", "CE", 100),   # Thu, not Tue
            _opt(trad, "2026-11-12", "25000", "PE", 150),
            _opt(trad, "2026-11-24", "25000", "CE", 900),
            _opt(trad, "2026-11-24", "25000", "PE", 900)]
    gm.load_bhavcopy(con, _write(tmp_path, rows, trad))
    assert _metrics(con)["chain_expiry"] == 20261112.0
    assert _metrics(con)["pcr_oi"] == 1.5


# ------------------------------------------- derived near month (items 7-9)

def test_near_month_basis_skips_the_settling_contract(con, tmp_path):
    """The whole point: 09-29's -28.4 is settlement convergence. Near month
    must be the 10-27 contract, whose +149.5 is comparable across sessions."""
    gm.load_bhavcopy(con, _write(tmp_path, _expiry_day_session(), "2026-09-29"))
    d = _metrics(con, source=gm.NEAR_MONTH_SRC)
    assert d["nifty_near_month_basis"] == 149.5
    assert d["nifty_near_month_expiry"] == 20261027.0
    assert d["nifty_near_month_days_to_expiry"] == 28.0


def test_per_contract_rows_are_retained_alongside_the_derived_ones(con, tmp_path):
    """Ground truth stays queryable, and `source` alone separates the two."""
    gm.load_bhavcopy(con, _write(tmp_path, _expiry_day_session(), "2026-09-29"))
    raw = _metrics(con, source="udiff_bhavcopy:BhavCopy_NSE_FO_0_0_0_20260929_F_0000.csv.zip")
    assert raw["nifty_2026-09-29_basis"] == -28.4      # the settling one, kept
    assert raw["nifty_2026-10-27_basis"] == 149.5
    assert not any(k.startswith("nifty_near_month") for k in raw)


def test_expiry_roll_is_visible_as_a_changed_stored_value(con, tmp_path):
    """A roll must not hide inside the basis series: near_month_expiry and
    days_to_expiry change, so a jump is explainable rather than mysterious."""
    gm.load_bhavcopy(con, _write(tmp_path, _expiry_day_session("2026-09-29"), "2026-09-29"))
    nxt = [_fut("2026-10-27", "2026-10-27", "24990", "25000"),
           _fut("2026-10-27", "2026-11-24", "25080", "25000")]
    gm.load_bhavcopy(con, _write(tmp_path, nxt, "2026-10-27"))
    s = {r["as_of"]: r["value"] for r in gm.series(
        con, "nifty_futures_basis", "nifty_near_month_expiry")}
    assert s == {"2026-09-29": 20261027.0, "2026-10-27": 20261124.0}
    dte = {r["as_of"]: r["value"] for r in gm.series(
        con, "nifty_futures_basis", "nifty_near_month_days_to_expiry")}
    assert dte == {"2026-09-29": 28.0, "2026-10-27": 28.0}


def test_no_near_month_row_when_every_contract_is_settling(con, tmp_path):
    """A missing row is honest; a settling basis labelled near-month is not."""
    trad = "2026-09-29"
    gm.load_bhavcopy(con, _write(tmp_path, [_fut(trad, trad, "24971.6", "25000.0")], trad))
    assert not _metrics(con, source=gm.NEAR_MONTH_SRC)


def test_near_month_is_per_symbol(con, tmp_path):
    trad = "2026-09-29"
    rows = [_fut(trad, "2026-10-27", "25149.5", "25000.0"),
            _fut(trad, "2026-10-27", "57100.0", "57000.0", sym="BANKNIFTY")]
    gm.load_bhavcopy(con, _write(tmp_path, rows, trad))
    d = _metrics(con, source=gm.NEAR_MONTH_SRC)
    assert d["nifty_near_month_basis"] == 149.5
    assert d["banknifty_near_month_basis"] == 100.0


def test_reloading_the_same_session_does_not_duplicate_rows(con, tmp_path):
    p = _write(tmp_path, _expiry_day_session(), "2026-09-29")
    a = gm.load_bhavcopy(con, p)
    before = con.execute("SELECT COUNT(*) c FROM node_metrics").fetchone()["c"]
    gm.load_bhavcopy(con, p)
    after = con.execute("SELECT COUNT(*) c FROM node_metrics").fetchone()["c"]
    assert before == after == a


# ----------------------------------------------------- the backfill loop

def test_plan_refuses_a_pre_2025_range_before_any_network_call():
    with pytest.raises(ValueError, match="NSE_HOLIDAYS_2024"):
        bf.plan(date(2024, 7, 1), date(2024, 12, 31))


def test_plan_separates_trading_sessions_from_holidays_and_weekends():
    sessions, skipped = bf.plan(date(2026, 10, 1), date(2026, 10, 7))
    assert sessions == [date(2026, 10, 1), date(2026, 10, 5), date(2026, 10, 6),
                        date(2026, 10, 7)]
    reasons = dict((d, r) for d, r in skipped)
    assert "Gandhi Jayanti" in reasons[date(2026, 10, 2)]
    assert "weekend" in reasons[date(2026, 10, 3)]


def _fake(responses, calls=None):
    """fetch stub: {date: (status, detail)} plus the file it should write."""
    def fetch(d, dest, timeout):
        if calls is not None:
            calls.append(d)
        status, detail, payload = responses[d]
        if payload is not None:
            dest.write_bytes(payload.read_bytes())
        return status, detail
    return fetch


def test_404_is_terminal_and_a_fault_is_not(con, tmp_path):
    """Both are curl exit 56 under `-f`; only the status separates them, and
    they must land in different outcomes -- one done, one retryable."""
    bf.init_progress(con)
    # a settled past range (Fri..Mon), so the 404 is the archive's final word
    d404, dfault = date(2026, 9, 4), date(2026, 9, 7)
    r = {d404: (404, "", None), dfault: (0, "connection reset", None)}
    t = bf.backfill(con, d404, dfault, pace=0, retries=0, breaker=99,
                    fetch=_fake(r), log=lambda *a: None)
    assert t["holiday_404"] == 1 and t["failed"] == 1
    p = bf.progress(con)
    assert p["2026-09-04"]["outcome"] == "holiday_404"
    assert p["2026-09-07"]["outcome"] == "failed"
    assert "connection reset" in p["2026-09-07"]["reason"]
    assert p["2026-09-05"]["outcome"] == "calendar_skip"   # every date explained


def test_resume_skips_terminal_dates_and_retries_failed_ones(con, tmp_path):
    bf.init_progress(con)
    a, b = date(2026, 9, 4), date(2026, 9, 7)
    first = {a: (404, "", None), b: (0, "fault", None)}
    bf.backfill(con, a, b, pace=0, retries=0, breaker=99,
                fetch=_fake(first), log=lambda *a: None)

    zp = _write(tmp_path, _expiry_day_session("2026-09-07"), "2026-09-07")
    calls: list[date] = []
    second = {a: (404, "", None), b: (200, "", zp)}
    t = bf.backfill(con, a, b, pace=0, retries=0, breaker=99,
                    fetch=_fake(second, calls), log=lambda *a: None)
    assert calls == [b]                      # the 404 was not refetched
    assert t["already_done"] == 1 and t["published"] == 1 and t["rows"] > 0
    assert bf.progress(con)["2026-09-07"]["outcome"] == "published"


def test_circuit_breaker_stops_the_run_and_says_what_is_left(con, tmp_path):
    bf.init_progress(con)
    start, end = date(2026, 10, 1), date(2026, 10, 16)
    sessions, _ = bf.plan(start, end)
    r = {d: (0, "edge refused", None) for d in sessions}
    calls: list[date] = []
    with pytest.raises(bf.CircuitBreakerTripped, match="unattempted"):
        bf.backfill(con, start, end, pace=0, retries=0, breaker=3,
                    fetch=_fake(r, calls), log=lambda *a: None)
    assert len(calls) == 3                   # stopped, did not grind on
    assert len(sessions) > 3


def test_breaker_counts_consecutive_failures_not_total(con, tmp_path):
    bf.init_progress(con)
    start, end = date(2026, 10, 1), date(2026, 10, 9)
    sessions, _ = bf.plan(start, end)
    # fault, 404, fault, ... -- never 2 in a row, so the breaker must not trip
    r = {d: ((0, "fault", None) if i % 2 == 0 else (404, "", None))
         for i, d in enumerate(sessions)}
    t = bf.backfill(con, start, end, pace=0, retries=0, breaker=2,
                    fetch=_fake(r), log=lambda *a: None)
    assert t["tripped"] is False and t["failed"] >= 2


def test_a_corrupt_200_body_is_a_failure_not_a_published_session(con, tmp_path):
    """Nothing else would report this: load_bhavcopy would raise mid-loop and
    the date would be neither recorded nor retried."""
    bf.init_progress(con)
    d = date(2026, 10, 1)
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"not a zip")
    t = bf.backfill(con, d, d, pace=0, retries=0, breaker=99,
                    fetch=_fake({d: (200, "", junk)}), log=lambda *a: None)
    assert t["failed"] == 1 and t["published"] == 0
    assert bf.progress(con)["2026-10-01"]["outcome"] == "failed"


def test_source_string_is_the_session_not_the_temp_path(con, tmp_path):
    """Re-run safety rests on this: the source must be derived from NSE's
    filename, so the same session always lands on the same primary key."""
    bf.init_progress(con)
    d = date(2026, 10, 5)
    zp = _write(tmp_path, _expiry_day_session("2026-10-05"), "2026-10-05")
    bf.backfill(con, d, d, pace=0, retries=0, breaker=99,
                fetch=_fake({d: (200, "", zp)}), log=lambda *a: None)
    srcs = {r["source"] for r in con.execute("SELECT DISTINCT source FROM node_metrics")}
    assert srcs == {"udiff_bhavcopy:BhavCopy_NSE_FO_0_0_0_20261005_F_0000.csv.zip",
                    gm.NEAR_MONTH_SRC}


def test_todays_404_is_retryable_not_a_permanent_hole(con, tmp_path, monkeypatch):
    """NSE publishes post-close, so a 404 on today's session means "not yet",
    not "never". Marking it terminal retires the newest session permanently on
    the first run of the day -- observed live on 2026-10-01."""
    bf.init_progress(con)
    # Pin "today" to a known NSE session: plan() drops weekends/holidays as
    # calendar_skip before any fetch, so a real date.today() made this test
    # fail on every non-session day.
    today = date(2026, 10, 16)

    class _Pinned(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(bf, "date", _Pinned)
    t = bf.backfill(con, today, today, pace=0, retries=0, breaker=99,
                    fetch=_fake({today: (404, "", None)}), log=lambda *a: None)
    assert t["not_yet_published"] == 1 and t["holiday_404"] == 0
    rec = bf.progress(con)[today.isoformat()]
    assert rec["outcome"] == "not_yet_published"
    assert rec["outcome"] not in bf.TERMINAL          # so a rerun retries it
    assert t["failed"] == 0                           # and it is not a fault
