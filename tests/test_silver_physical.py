import html
import json
from datetime import date, datetime

import pytest

from stock_tracker.utils import silver_physical as sp


def ibja(chart, am="", pm="", am_history=()):
    """The parts of ibjarates.com that are read. chart: {"24/12/2026": rate}."""
    data = html.escape(json.dumps({"labels": list(chart), "silverRate": list(chart.values())}))
    rows = "".join(f'<td data-label="AM"><strong>{d}</strong></td>\n<td data-label="Gold 999">125720</td>\n'
                   f'<td data-label="Silver 999">{v} </td>' for d, v in am_history)
    return (f'<span id="lblSilver999_AM">{am}</span><span id="lblSilver999_PM">{pm}</span>{rows}'
            f'<input id="HdnSilver" value="{data}" />')


def retail(day="29 December 2026", price="&#x20b9;1,60,000"):
    return (f"<title>Silver Rate Today ({day}), Silver Price in India</title>"
            f'<span id="silver-1kg-price">{price}</span>')


def augmont(price="151.93"):
    return f'alt="live rate"> Digi Silver Price<span class="flex text-completed"> {price}/g <img></span>'


CHART = {"24/12/2026": 147800, "28/12/2026": 146864}
D28, D29 = date(2026, 12, 28), date(2026, 12, 29)


@pytest.fixture
def con(tmp_path):
    return sp.connect(str(tmp_path / "s.db"))


def go(con, ibja_page, retail_page=None, day=29, hour=19, augmont_page=augmont()):
    pages = {"ibja": ibja_page, "retail": retail_page or retail(f"{day} December 2026"),
             "augmont": augmont_page}
    return sp.run(con, datetime(2026, 12, day, hour, tzinfo=sp.IST), fetch=pages.__getitem__)


def test_table_matching_the_chart_belongs_to_the_charts_last_day():
    rows = sp.parse_ibja(ibja(CHART, 146746, 146864, [("24/12/2026", 147826)]), D29)
    assert rows == [(date(2026, 12, 24), "AM", 147826), (date(2026, 12, 24), "PM", 147800),
                    (D28, "AM", 146746), (D28, "PM", 146864)]


def test_an_am_rate_alone_is_todays():
    assert sp.parse_ibja(ibja(CHART, 150000, ""), D29)[-1] == (D29, "AM", 150000)


def test_a_table_ahead_of_the_chart_is_todays():
    assert sp.parse_ibja(ibja(CHART, 150000, 151000), D29)[-2:] == [
        (D29, "AM", 150000), (D29, "PM", 151000)]


def test_retail_reads_the_kilo_rate():
    assert sp.parse_retail(retail(), D29) == [(D29, "DAY", 160000)]


@pytest.mark.parametrize("page", [
    "<html>maintenance</html>", retail(price="&#x20b9;160"), retail("1 December 2026")])
def test_a_changed_implausible_or_stale_retail_page_is_an_error(page):
    with pytest.raises(ValueError):
        sp.parse_retail(page, D29)


@pytest.mark.parametrize("page", [
    "<html>maintenance</html>", ibja(CHART, 146, 146), ibja({"01/12/2026": 147800}, "", "")])
def test_a_changed_implausible_or_stale_ibja_page_is_an_error(page):
    with pytest.raises(ValueError):
        sp.parse_ibja(page, D29)


def test_the_first_run_stores_history_quietly_and_a_rerun_adds_nothing(con):
    page = ibja({"24/12/2026": 100000, "28/12/2026": 146864}, 146746, 146864)
    assert go(con, page) == {"alerts": [], "errors": []}
    n = con.execute("SELECT COUNT(*) FROM prints").fetchone()[0]
    assert go(con, page)["alerts"] == []
    assert n == 5 == con.execute("SELECT COUNT(*) FROM prints").fetchone()[0]


def test_a_two_percent_print_alerts_once(con):
    go(con, ibja(CHART, 146746, 146864))
    assert go(con, ibja(CHART, 149700, ""))["alerts"] == []  # +1.9%
    big = ibja(CHART, 149700, 146000)  # -2.5% from the AM print
    assert ["IBJA -2.5%" in a for a in go(con, big)["alerts"]] == [True]
    assert go(con, big)["alerts"] == []


def test_the_gap_waits_for_the_same_day_and_a_slow_drift_still_alerts(con):
    def day(d, price):
        return go(con, ibja({f"{d}/12/2026": 100000}, 100000, 100000),
                  retail(f"{d} December 2026", f"{price}"), day=d)["alerts"]
    go(con, ibja({"27/12/2026": 100000}, 100000, 100000), retail("28 December 2026", "150000"), day=28)
    assert con.execute("SELECT COUNT(*) FROM gaps").fetchone()[0] == 0
    assert day(29, 106000) == []       # first gap, the baseline
    assert day(30, 107200) == []       # 1.2 points
    assert day(31, 108400) == ["Retail gap over IBJA 6.0% -> 8.4% (2026-12-31)"]
    assert day(31, 108400) == []


def test_an_afternoon_move_in_ibja_does_not_reopen_the_days_gap(con):
    go(con, ibja({"28/12/2026": 100000}, 100000, 100000), retail("28 December 2026", "106000"), day=28)
    go(con, ibja({"28/12/2026": 100000}, 100000, ""), retail(price="106000"))
    alerts = go(con, ibja({"28/12/2026": 100000}, 100000, 95000), retail(price="106000"))["alerts"]
    assert alerts == ["IBJA -5.0% to Rs 95,000/kg (2026-12-29 PM)"]
    assert con.execute("SELECT gap_pct FROM gaps WHERE day='2026-12-29'").fetchone()[0] == pytest.approx(6)


def test_a_broken_source_alerts_on_the_second_failure_only_and_again_after_recovery(con):
    good, bad = ibja(CHART, 146746, 146864), "<html></html>"
    seen = [len(go(con, p)["alerts"]) for p in (bad, bad, bad, good, bad, bad)]
    assert seen == [0, 1, 0, 0, 0, 1]
    assert con.execute("SELECT COUNT(*) FROM prints WHERE source='retail'").fetchone()[0] == 1


def test_augmont_is_read_per_gram_and_stored_per_kilo():
    assert sp.parse_augmont(augmont(), D29) == [(D29, "DAY", 151930)]


@pytest.mark.parametrize("page", ["<html></html>", augmont("1.52")])
def test_a_changed_or_implausible_augmont_page_is_an_error(page):
    with pytest.raises(ValueError):
        sp.parse_augmont(page, D29)


def test_augmont_is_reported_but_never_alerts(con):
    page = ibja(CHART, 146746, 146864)
    for a in (augmont(), augmont("190.00"), "<html></html>", "<html></html>"):
        result = go(con, page, augmont_page=a)
        assert result["alerts"] == []
    assert result["errors"] and "190,000" in sp.report(con) and "augmont: ValueError" in sp.report(con)
