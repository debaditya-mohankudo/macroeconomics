"""A cached history that lags the live quote must not reach the weekly signal."""
import pandas as pd
import pytest

from stock_tracker.utils import update_run as ur

PRICE = {"date": "2026-12-04", "open": 73.0, "high": 76.0, "low": 72.0, "close": 75.92, "volume": 100}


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

    def fake(ticker, period, refresh=False):
        calls.append(refresh)
        return downloaded if refresh else cached

    monkeypatch.setattr(ur, "fetch_data", fake)
    df = ur._history_with_quote("VSXY", "1y", PRICE)
    assert sum(calls) == refreshes
    assert str(df.index[-1].date()) == "2026-12-04"
    assert df["Close"].iloc[-1] == 75.92
