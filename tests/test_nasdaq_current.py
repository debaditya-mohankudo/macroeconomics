import json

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
