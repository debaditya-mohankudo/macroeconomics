import pandas as pd
import pytest

from stock_tracker.utils.update_run import MIN_WEEKLY_BARS, _align_weekly_closes

TICKERS = ["A.NS", "B.NS", "^IDX"]
N = MIN_WEEKLY_BARS + 2


def _series(dates, start=100.0):
    return pd.Series([start + i for i in range(len(dates))], index=dates)


def _frame(index_dates=None):
    # yfinance shape: stocks' weekly bars are Monday-dated, the index's Friday-dated,
    # so no single row has every ticker.
    mondays = pd.date_range("2026-06-08", periods=N, freq="7D")
    fridays = mondays + pd.Timedelta(days=4)
    raw = pd.DataFrame({"A.NS": _series(mondays), "B.NS": _series(mondays, 10.0)})
    idx = _series(fridays if index_dates is None else index_dates, 1000.0)
    return raw.join(idx.rename("^IDX"), how="outer")


def test_misaligned_index_and_stocks_survive_alignment():
    raw = _frame()
    assert raw.dropna().empty  # the old behaviour: everything dropped
    out, unavailable = _align_weekly_closes(raw, TICKERS)
    assert unavailable == {}
    assert list(out.columns) == TICKERS
    assert len(out) == N
    assert out.iloc[-1].notna().all()


def test_index_with_a_single_bar_is_dropped_not_zeroing_returns():
    # ^CNXAUTO's real shape: one weekly bar in the whole window.
    raw = _frame(index_dates=[pd.Timestamp("2026-09-18")])
    out, unavailable = _align_weekly_closes(raw, TICKERS)
    assert unavailable == {"^IDX": 1}
    assert list(out.columns) == ["A.NS", "B.NS"]
    assert len(out) == N
    assert out.iloc[-1]["A.NS"] != out.iloc[0]["A.NS"]  # a real return, not 0.0


def test_tracked_stock_with_no_data_is_an_error():
    raw = _frame()
    raw["A.NS"] = float("nan")
    with pytest.raises(ValueError, match=r"A\.NS"):
        _align_weekly_closes(raw, TICKERS)


def test_already_aligned_frame_is_unchanged():
    fridays = pd.date_range("2026-06-12", periods=N, freq="7D")
    raw = pd.DataFrame({t: _series(fridays) for t in TICKERS})
    out, unavailable = _align_weekly_closes(raw, TICKERS)
    assert unavailable == {}
    pd.testing.assert_frame_equal(out, raw, check_freq=False)
