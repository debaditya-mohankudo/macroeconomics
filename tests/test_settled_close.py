"""A daily bar with no close is filled from Yahoo's quote only when that quote is provably the close."""

import math
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from stock_tracker.utils import graph_metrics as gm
from stock_tracker.utils import investor_view as iv
from stock_tracker.utils import price_tools as pt
from stock_tracker.utils import settled_close as sc
from stock_tracker.utils import update_run as ur
from stock_tracker.utils.db_init import init_db
from stock_tracker.utils.settled_close import fill_missing_close, quoted_close

NY, IST = "America/New_York", "Asia/Kolkata"
NAN = float("nan")
DAY = date(2026, 12, 24)


def meta(at, end, tz=NY, price=157.05):
    return {"exchangeTimezoneName": tz, "regularMarketPrice": price,
            "regularMarketTime": pd.Timestamp(at, tz=tz),
            "currentTradingPeriod": {"regular": {"end": pd.Timestamp(end, tz=tz)}}}


def bars(closes, tz=NY, end="2026-12-24"):
    idx = pd.bdate_range(end=end, periods=len(closes), tz=tz)
    return pd.DataFrame({"Open": 154.9, "High": 161.87, "Low": 154.52, "Close": closes, "Volume": 1000.0}, index=idx)


@pytest.mark.parametrize("at,end,tz,ok", [
    ("2026-12-24 13:00:01", "2026-12-24 13:00", NY, True),    # early close
    ("2026-12-23 16:00:00", "2026-12-23 16:00", NY, False),   # an older session's quote
    ("2026-12-24 12:59:59", "2026-12-24 13:00", NY, False),   # still trading
    ("2026-12-24 13:00:01", "2026-12-24 16:00", NY, False),   # mid-session on a full day
    ("2026-12-24 13:00:01", "2026-12-28 16:00", NY, True),    # Yahoo has moved on to the next session
    ("2026-12-24 13:00:01", "2026-12-23 16:00", NY, False),   # trading period older than the bar
    ("2026-12-24 15:38:07", "2026-12-24 15:30", IST, True),   # NSE auction price
    ("2026-12-24 15:30:02", "2026-12-24 15:30", IST, False),  # NSE, before the auction print
])
def test_quote_is_used_only_when_it_is_that_sessions_close(at, end, tz, ok):
    assert quoted_close(meta(at, end, tz), DAY) == (157.05 if ok else None)


def test_epoch_times_and_blank_metadata():
    m = meta("2026-12-24 13:00:01", "2026-12-24 13:00")
    m["regularMarketTime"] = 1798135201
    assert quoted_close(m, DAY) == 157.05
    assert quoted_close({}, DAY) is None
    assert quoted_close({**m, "regularMarketPrice": NAN}, DAY) is None


def test_only_a_blank_last_bar_is_filled():
    m = meta("2026-12-24 13:00:01", "2026-12-24 13:00")
    raw = bars([150.0, NAN, NAN])
    out, filled = fill_missing_close(raw, m)
    assert filled and out["Close"].iloc[-1] == 157.05 and math.isnan(out["Close"].iloc[1])
    assert math.isnan(raw["Close"].iloc[-1])
    out, filled = fill_missing_close(bars([150.0, 151.0]), m)
    assert not filled and out["Close"].iloc[-1] == 151.0


def fake_yahoo(monkeypatch, module, frame, metadata):
    tk = SimpleNamespace(history=lambda **k: frame, history_metadata=metadata, info={})
    monkeypatch.setattr(module.yf, "Ticker", lambda t: tk)


def run_price(monkeypatch, tmp_path, frame, metadata, now, exchange_file):
    fake_yahoo(monkeypatch, ur, frame, metadata)
    monkeypatch.setattr(ur, "effective_trading_datetime", lambda exchange: now)
    monkeypatch.setattr(ur, "fetch_nasdaq_settled_ohlc", exchange_file)
    db = init_db(str(tmp_path / "p.db"))
    out = ur.update_price(db, "ANT", "NASDAQ")
    return out, [r[0] for r in db.execute("SELECT close FROM price_history")]


def down(*a):
    raise OSError("curl 92")


SETTLED = datetime(2026, 12, 24, 16, 0)
EARLY = meta("2026-12-24 13:00:01", "2026-12-24 13:00")


def test_update_price_falls_back_to_the_quote_and_says_so(monkeypatch, tmp_path):
    out, stored = run_price(monkeypatch, tmp_path, bars([152.91, NAN]), EARLY, SETTLED, down)
    assert stored == [157.05] and out["price_source"] == "yahoo_quote" and "curl 92" in out["warning"]


def test_update_price_prefers_the_exchange_file(monkeypatch, tmp_path):
    official = {"open": 1.0, "high": 3.0, "low": 1.0, "close": 2.0, "volume": 5}
    out, stored = run_price(monkeypatch, tmp_path, bars([152.91, NAN]), EARLY, SETTLED, lambda *a: official)
    assert stored == [2.0] and out["price_source"] == "nasdaq_api" and "close_source" not in out


def test_update_price_writes_nothing_without_a_provable_close(monkeypatch, tmp_path):
    midday = meta("2026-12-24 12:00", "2026-12-24 13:00")
    out, stored = run_price(monkeypatch, tmp_path, bars([152.91, NAN]), midday, SETTLED, down)
    assert stored == [] and math.isnan(out["close"]) and "NOT written" in out["warning"]


def test_update_price_never_stores_an_older_bar_under_the_new_session(monkeypatch, tmp_path):
    later = datetime(2026, 12, 28, 16, 0)
    out, stored = run_price(monkeypatch, tmp_path, bars([152.91, NAN]), EARLY, later, down)
    assert stored == [] and math.isnan(out["close"])


MONDAY = datetime(2026, 12, 28, 16, 0)
FULL = [152.91, 157.05]


@pytest.mark.parametrize("now", [MONDAY, datetime(2026, 12, 28, 9, 31)])
def test_update_price_treats_a_complete_older_bar_as_missing(monkeypatch, tmp_path, now):
    out, stored = run_price(monkeypatch, tmp_path, bars(FULL), EARLY, now, down)
    assert stored == [] and not out["written_to_price_history"]
    assert all(math.isnan(out[k]) for k in ("open", "high", "low", "close")) and out["volume"] is None
    assert "2026-12-24, not 2026-12-28" in out["warning"]


def test_update_price_replaces_a_complete_older_bar_from_the_exchange_file(monkeypatch, tmp_path):
    official = {"open": 1.0, "high": 3.0, "low": 1.0, "close": 2.0, "volume": 5}
    out, stored = run_price(monkeypatch, tmp_path, bars(FULL), EARLY, MONDAY, lambda *a: official)
    assert stored == [2.0] and out["price_source"] == "nasdaq_api" and out["date"] == "2026-12-28"


def test_a_pre_open_run_still_writes_the_last_session(monkeypatch, tmp_path):
    pre_open = datetime(2026, 12, 28, 8, 0)
    session = ur.effective_trading_datetime(pre_open, exchange="NASDAQ")
    out, stored = run_price(monkeypatch, tmp_path, bars(FULL), EARLY, session, down)
    assert stored == [157.05] and out["date"] == "2026-12-24" and "warning" not in out
    monkeypatch.setattr(pt, "effective_trading_datetime", lambda exchange: session)
    path = str(tmp_path / "manual.db")
    init_db(path).close()
    assert pt.write_price(path, ur.fetch_live_quote("ANT"), "NASDAQ")["written"]


def test_update_price_before_the_clock_close_is_not_stored(monkeypatch, tmp_path):
    out, stored = run_price(monkeypatch, tmp_path, bars([152.91, NAN]), EARLY, datetime(2026, 12, 24, 14, 0), down)
    assert stored == [] and out["close"] == 157.05


@pytest.mark.parametrize("closes", [[152.91, NAN], FULL])
@pytest.mark.parametrize("session,stored", [(SETTLED, [157.05]), (MONDAY, [])])
def test_manual_write_refuses_a_bar_from_an_older_session(monkeypatch, tmp_path, session, stored, closes):
    fake_yahoo(monkeypatch, ur, bars(closes), EARLY)
    monkeypatch.setattr(pt, "effective_trading_datetime", lambda exchange: session)
    path = str(tmp_path / "p.db")
    db = init_db(path)
    out = pt.write_price(path, ur.fetch_live_quote("ANT"), "NASDAQ")
    assert out["written"] == bool(stored) and ("2026-12-24" in out.get("reason", "")) == (not stored)
    assert [r[0] for r in db.execute("SELECT close FROM price_history")] == stored


@pytest.mark.parametrize("at,price,missing", [("15:38:07", 2900.0, None), ("12:00", 3270.0, "2026-12-24")])
def test_investor_view_uses_the_quote_or_warns(monkeypatch, tmp_path, at, price, missing):
    fake_yahoo(monkeypatch, iv, bars([3000.0] * 298 + [3270.0, NAN], IST),
               meta(f"2026-12-24 {at}", "2026-12-24 15:30", IST, 2900.0))
    monkeypatch.setattr(iv, "effective_trading_date", lambda exchange: DAY)
    monkeypatch.setattr(iv, "load_config", lambda s: {
        "yf_ticker": "X.NS", "exchange": "NSE", "db_path": str(tmp_path / "none.db")})
    v = iv.build("x")
    assert (v["price"], v["missing_close"]) == (price, missing)
    assert ("WARNING: Yahoo has no 2026-12-24 close" in iv.render(v)) == bool(missing)


# --- readers of daily history (task:b1d127d8) ---

PROVEN = meta("2026-12-24 13:00:01", "2026-12-24 13:00")
UNPROVEN = meta("2026-12-23 16:00:00", "2026-12-23 16:00")


def stub_ticker(monkeypatch, frame, m):
    import yfinance as yf
    asked = []

    def history(**kw):
        asked.append(kw)
        return frame
    monkeypatch.setattr(yf, "Ticker", lambda t: SimpleNamespace(history=history, history_metadata=m))
    return asked


def test_daily_closes_fills_the_latest_session(monkeypatch, capsys):
    frame = bars([150.0, NAN]).assign(**{"Adj Close": [149.0, NAN]})
    asked = stub_ticker(monkeypatch, frame, PROVEN)
    assert sc.daily_closes("ANT", period="5d").tolist() == [150.0, 157.05]
    assert sc.daily_closes("ANT", period="5d", adjusted=True).tolist() == [149.0, 157.05]
    assert all(kw["auto_adjust"] is False for kw in asked)  # True makes yfinance drop a blank index bar
    assert capsys.readouterr().err == ""


def test_daily_closes_names_the_session_it_lacks(monkeypatch, capsys):
    stub_ticker(monkeypatch, bars([150.0, NAN]), UNPROVEN)
    assert sc.daily_closes("ANT", period="5d").tolist() == [150.0]
    assert "WARNING ANT: Yahoo has no close yet for 2026-12-24" in capsys.readouterr().err


def test_no_quote_request_when_the_close_is_there(monkeypatch):
    asked = stub_ticker(monkeypatch, bars([1.0]), PROVEN)
    sc.fill_latest_close(bars([150.0, 151.0]), "ANT")
    assert asked == []


def test_graph_store_download_fills_only_the_blank_ticker(monkeypatch):
    """A market that was shut that day has no bar, so there is nothing to fill."""
    import yfinance as yf
    ant = bars([150.0, NAN], tz=None).assign(**{"Adj Close": [150.0, NAN]})
    shut = bars([10.0, 11.0], tz=None).assign(**{"Adj Close": [9.0, 11.0]})
    shut.iloc[-1] = NAN
    monkeypatch.setattr(yf, "download", lambda *a, **k: pd.concat({"ANT": ant, "SHUT": shut}, axis=1).swaplevel(axis=1))
    asked = stub_ticker(monkeypatch, ant, PROVEN)
    out = gm._yf_fetch(["ANT", "SHUT"], "2026-12-23")
    assert out["ANT"] == [("2026-12-23", 150.0, 1000.0), ("2026-12-24", 157.05, 1000.0)]
    assert out["SHUT"] == [("2026-12-23", 9.0, 1000.0)]
    assert len(asked) == 1
