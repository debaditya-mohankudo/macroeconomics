"""The S/R chart compares its levels with the actual close, so it needs traded prices."""

import sqlite3

import pandas as pd
import pytest

from stock_tracker.utils import chart_tools as C


def _bars(start, n, price):
    close = [price + i % 5 for i in range(n)]
    return pd.DataFrame(
        {"Open": close, "High": [c + 1 for c in close], "Low": [c - 1 for c in close],
         "Close": close, "Adj Close": [c * 0.9 for c in close], "Volume": [100] * n},
        index=pd.date_range(start, periods=n, freq="7D", name="Date"),
    )


def test_history_is_prices_as_traded(monkeypatch):
    asked = []
    monkeypatch.setattr(C.yf, "download", lambda t, **kw: asked.append(kw) or _bars("2026-01-05", 10, 100.0))
    df = C.fetch_weekly_ohlc("TEST.NS", "1y")
    assert asked[0]["auto_adjust"] is False
    assert asked[0]["period"] == "1y"
    assert df["Close"].iloc[0] == 100.0


def test_a_rerun_replaces_the_saved_bars(tmp_path, monkeypatch):
    """Bars saved on an old price basis must not reach the next chart."""
    db = str(tmp_path / "chart.db")
    monkeypatch.setattr(C.yf, "download", lambda t, **kw: _bars("2025-01-06", 10, 500.0))
    C.analyze_sr_chart("TEST.NS", db_path=db)
    monkeypatch.setattr(C.yf, "download", lambda t, **kw: _bars("2026-01-05", 10, 100.0))
    result = C.analyze_sr_chart("TEST.NS", db_path=db)

    assert result["df"]["High"].max() < 110
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*), MIN(date), MAX(high) < 110 FROM index_price_history").fetchone() == (10, "2026-01-05", 1)
    con.close()


def test_no_data_is_an_error(monkeypatch):
    monkeypatch.setattr(C.yf, "download", lambda t, **kw: pd.DataFrame())
    with pytest.raises(ValueError, match="TEST.NS"):
        C.fetch_weekly_ohlc("TEST.NS")


def test_plot_prints_nothing(tmp_path, monkeypatch, capfd):
    """The MCP server speaks JSON-RPC on stdout, so a printed chart breaks the client."""
    monkeypatch.setattr(C.yf, "download", lambda t, **kw: _bars("2026-01-05", 10, 100.0))
    monkeypatch.setattr(C.home, "data_path", lambda rel: str(tmp_path / rel))
    result = C.plot_sr_chart("TEST.NS", db_path=str(tmp_path / "chart.db"))
    assert (tmp_path / "charts/TEST.NS_sr_chart.png").stat().st_size > 0
    assert result["status"] == "success"
    assert capfd.readouterr().out == ""
