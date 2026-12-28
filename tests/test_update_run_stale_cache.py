"""A cached history that lags the live quote must not reach the weekly signal."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from stock_tracker.utils import update_run as ur  # puts wyckoff_analyzer/ on sys.path

import wyckoff_accumulation_analyzer as W  # noqa: E402  isort: skip

PRICE = {"date": "2026-12-04", "open": 73.0, "high": 76.0, "low": 72.0, "close": 75.92, "volume": 100,
         "written_to_price_history": True}


def _frame(*bars):
    return pd.DataFrame(
        [{"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1.0} for _, c in bars],
        index=pd.to_datetime([d for d, _ in bars]),
    )


STALE = _frame(("2026-12-03", 69.26))
FRESH = _frame(("2026-12-03", 69.26), ("2026-12-04", 75.92))


@pytest.mark.parametrize("cached, downloaded, refreshes", [
    (FRESH, FRESH, 0),
    (STALE, FRESH, 1),
    (_frame(("2026-12-03", 69.26), ("2026-12-04", 70.0)), FRESH, 1),  # half-formed bar
    (STALE, STALE, 1),  # yfinance lags too: the quote is appended
])
def test_history_agrees_with_quote(monkeypatch, cached, downloaded, refreshes):
    calls = []

    def fake(ticker, period, refresh=False, max_age_days=None):
        calls.append(refresh)
        return downloaded if refresh else cached

    monkeypatch.setattr(ur, "fetch_data", fake)
    df = ur._history_with_quote("VSXY", "1y", PRICE, "NASDAQ")
    assert sum(calls) == refreshes
    assert str(df.index[-1].date()) == "2026-12-04"
    assert df["Close"].iloc[-1] == 75.92


@pytest.mark.parametrize("settled, cached_hours_ago, volume", [
    (True, 2, 900.0),    # cached an hour before the close: partial, though its close matches
    (True, 0.5, 400.0),  # cached after the close: served as is
    (False, 2, 400.0),   # still trading: nothing newer to wait for
])
def test_bar_cached_before_the_close_is_downloaded_again(monkeypatch, tmp_path, settled, cached_hours_ago, volume):
    monkeypatch.setattr(W, "DB_PATH", str(tmp_path / "cache.db"))
    W._save_cache("ANT", "1y", FRESH.assign(Volume=400.0))
    stamp = (datetime.now() - timedelta(hours=cached_hours_ago)).isoformat()
    con = W.sqlite3.connect(W.DB_PATH)
    con.execute("UPDATE ohlcv_cache SET fetched_at=?", (stamp,))
    con.commit()
    con.close()
    monkeypatch.setattr(W.yf, "download", lambda *a, **k: FRESH.assign(Volume=900.0))
    closed_at = datetime.now(timezone.utc) - timedelta(hours=1)
    monkeypatch.setattr(ur, "effective_trading_datetime", lambda exchange: closed_at)

    df = ur._history_with_quote("ANT", "1y", {**PRICE, "written_to_price_history": settled}, "NASDAQ")
    assert df["Volume"].iloc[-1] == volume
    assert W._load_cache("ANT", "1y")[0]["Volume"].iloc[-1] == volume  # what fetch_wyckoff reads next
