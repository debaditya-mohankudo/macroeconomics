import json
from datetime import date

import pytest

from stock_tracker.utils import update_run


def _serve(monkeypatch, by_class):
    monkeypatch.setattr(update_run, "_fetch_via_curl",
                        lambda url: json.dumps({"data": by_class.get(url.rsplit("=", 1)[1])}))


def test_overnight_price_and_change_vs_close(monkeypatch):
    _serve(monkeypatch, {"stocks": {
        "marketStatus": "Global Trading Session",
        "primaryData": {"lastSalePrice": "$115.49", "bidPrice": "$115.10", "askPrice": "$115.49"},
        "secondaryData": {"lastSalePrice": "$115.83"}}})
    q = update_run.fetch_nasdaq_current("ANT")
    assert (q["price"], q["close"], q["change_vs_close_pct"]) == (115.49, 115.83, -0.29)


def test_etf_fallback_without_close(monkeypatch):
    _serve(monkeypatch, {"etf": {"primaryData": {"lastSalePrice": "$1,722.61", "bidPrice": "N/A"},
                                 "secondaryData": None}})
    q = update_run.fetch_nasdaq_current("SPY")
    assert (q["price"], q["close"], q["change_vs_close_pct"], q["bid"]) == (1722.61, None, None, None)


def test_unknown_ticker_raises(monkeypatch):
    _serve(monkeypatch, {})
    with pytest.raises(ValueError):
        update_run.fetch_nasdaq_current("ZZZZ")


def test_settled_ohlc_asks_one_day_past_the_target(monkeypatch):
    """Nasdaq can leave the `todate` session out (ANT 2026-12-14)."""
    def serve(url):
        row = {"date": "12/14/2026", "close": "$123.21", "volume": "153,819,200",
               "open": "$117.55", "high": "$131.18", "low": "$117.25"}
        rows = [row] if "todate=2026-12-15" in url else []
        return json.dumps({"data": {"tradesTable": {"rows": rows}}})

    monkeypatch.setattr(update_run, "_fetch_via_curl", serve)
    bar = update_run.fetch_nasdaq_settled_ohlc("ANT", date(2026, 12, 14))
    assert (bar["close"], bar["volume"]) == (123.21, 153819200)
