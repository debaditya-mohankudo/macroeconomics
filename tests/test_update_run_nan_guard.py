import math

from stock_tracker.utils import update_run as ur


def test_update_run_stops_before_derived_writes_on_nan_ohlc(monkeypatch):
    nan = float("nan")
    quote = {"open": nan, "high": nan, "low": nan, "close": nan, "volume": 1_606_214,
             "date": "2026-10-06", "written_to_price_history": False,
             "warning": "yfinance OHLC is NaN"}

    class _DB:
        def commit(self): pass
        def close(self): pass

    monkeypatch.setattr(ur, "load_config", lambda slug: {"db_path": "x", "yf_ticker": "MDB", "exchange": "NASDAQ"})
    monkeypatch.setattr(ur, "init_db", lambda p: _DB())
    monkeypatch.setattr(ur, "read_prior_state", lambda db: {})
    monkeypatch.setattr(ur, "update_price", lambda db, t, e: quote)

    def boom(*a, **k):
        raise AssertionError("derived step ran on a NaN price")

    for fn in ("fetch_data", "write_wyckoff", "update_fib", "update_dma", "write_vpoc", "update_short_volume"):
        monkeypatch.setattr(ur, fn, boom)

    out = ur.update_run("mongodb")
    assert out["status"] == "price_unavailable"
    assert math.isnan(out["price"]["close"])
