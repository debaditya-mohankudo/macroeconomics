"""
Cache freshness and error-handling tests (task ab4f6702).

fetched_at was always written but never read back, so a cache entry served forever
regardless of age and an unattended daily run silently analysed stale prices.

These use a temporary DB via monkeypatching DB_PATH — they never touch the real
.wyckoff_cache.db and never hit the network.
"""

from datetime import datetime, timedelta

import pandas as pd
import pytest

import wyckoff_accumulation_analyzer as W


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "DB_PATH", str(tmp_path / "test_cache.db"))
    return W.DB_PATH


@pytest.fixture
def sample() -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=5, freq="D")
    return pd.DataFrame(
        {"Open": [1.0] * 5, "High": [2.0] * 5, "Low": [0.5] * 5,
         "Close": [1.5] * 5, "Volume": [100.0] * 5},
        index=idx,
    )


def _age_the_cache(db_path: str, days: float) -> None:
    """Rewrite fetched_at to simulate an entry written `days` ago."""
    import sqlite3
    stamp = (datetime.now() - timedelta(days=days)).isoformat()
    con = sqlite3.connect(db_path)
    con.execute("UPDATE ohlcv_cache SET fetched_at=?", (stamp,))
    con.commit()
    con.close()


# ══════════════════════════════════════════════════════════════
# round-trip
# ══════════════════════════════════════════════════════════════
def test_save_then_load_roundtrip(tmp_db, sample):
    W._save_cache("TEST.NS", "1y", sample)
    loaded = W._load_cache("TEST.NS", "1y")

    assert loaded is not None
    df, age_days = loaded
    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert len(df) == len(sample)
    assert age_days < 1.0  # just written


def test_load_missing_entry_returns_none(tmp_db):
    assert W._load_cache("NOSUCH.NS", "1y") is None


def test_load_reports_age(tmp_db, sample):
    W._save_cache("TEST.NS", "1y", sample)
    _age_the_cache(tmp_db, days=30)

    _, age_days = W._load_cache("TEST.NS", "1y")
    assert age_days == pytest.approx(30, abs=0.1)


def test_unparseable_timestamp_is_treated_as_infinitely_old(tmp_db, sample):
    """A corrupt fetched_at must never look fresh."""
    import sqlite3
    W._save_cache("TEST.NS", "1y", sample)
    con = sqlite3.connect(tmp_db)
    con.execute("UPDATE ohlcv_cache SET fetched_at='not-a-date'")
    con.commit()
    con.close()

    _, age_days = W._load_cache("TEST.NS", "1y")
    assert age_days == float("inf")


# ══════════════════════════════════════════════════════════════
# max-age policy
# ══════════════════════════════════════════════════════════════
def test_fresh_cache_is_served_without_network(tmp_db, sample):
    W._save_cache("TEST.NS", "1y", sample)
    df = W.fetch_data("TEST.NS", "1y", max_age_days=7)
    assert len(df) == len(sample)


def test_stale_cache_is_not_served(tmp_db, sample, monkeypatch):
    """Past the limit it must re-download rather than quietly serve old prices."""
    W._save_cache("TEST.NS", "1y", sample)
    _age_the_cache(tmp_db, days=30)

    monkeypatch.setattr(W.yf, "download",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("network")))
    with pytest.raises(W.WyckoffDataError):
        W.fetch_data("TEST.NS", "1y", max_age_days=7)


def test_none_max_age_accepts_any_age(tmp_db, sample):
    """Offline escape hatch — the CLI maps --max-cache-age -1 to this."""
    W._save_cache("TEST.NS", "1y", sample)
    _age_the_cache(tmp_db, days=5000)

    df = W.fetch_data("TEST.NS", "1y", max_age_days=None)
    assert len(df) == len(sample)


def test_refresh_bypasses_even_a_fresh_cache(tmp_db, sample, monkeypatch):
    W._save_cache("TEST.NS", "1y", sample)
    monkeypatch.setattr(W.yf, "download",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("network")))
    with pytest.raises(W.WyckoffDataError):
        W.fetch_data("TEST.NS", "1y", refresh=True)


# ══════════════════════════════════════════════════════════════
# errors are raised, not fatal
# ══════════════════════════════════════════════════════════════
def test_download_failure_raises(tmp_db, monkeypatch):
    monkeypatch.setattr(W.yf, "download",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(W.WyckoffDataError, match="boom"):
        W.fetch_data("NOSUCH.NS", "1y")


def test_empty_response_raises(tmp_db, monkeypatch):
    monkeypatch.setattr(W.yf, "download", lambda *a, **k: pd.DataFrame())
    with pytest.raises(W.WyckoffDataError, match="No data"):
        W.fetch_data("NOSUCH.NS", "1y")


def test_error_is_catchable_so_batch_callers_survive(tmp_db, monkeypatch):
    """
    The point of the change: one bad ticker must not end the run. sys.exit raised
    SystemExit, which a plain `except Exception` would not catch.
    """
    monkeypatch.setattr(W.yf, "download", lambda *a, **k: pd.DataFrame())

    survived = []
    for ticker in ("BAD1.NS", "BAD2.NS"):
        try:
            W.fetch_data(ticker, "1y")
        except W.WyckoffDataError:
            survived.append(ticker)

    assert survived == ["BAD1.NS", "BAD2.NS"]
    assert issubclass(W.WyckoffDataError, Exception)
    assert not issubclass(W.WyckoffDataError, SystemExit)


def test_save_replaces_snapshot_not_merges(tmp_db, sample):
    """Dates that rolled out of a rolling-period window must not linger."""
    W._save_cache("TEST.NS", "1y", sample)  # 2026-01-01..05
    later = sample.copy()
    later.index = pd.date_range("2026-01-03", periods=5, freq="D")  # 01-03..07
    W._save_cache("TEST.NS", "1y", later)

    df, _ = W._load_cache("TEST.NS", "1y")
    assert list(df.index.strftime("%Y-%m-%d")) == [
        "2026-01-03", "2026-01-04", "2026-01-05", "2026-01-06", "2026-01-07"]


def test_save_leaves_other_ticker_and_period_alone(tmp_db, sample):
    W._save_cache("A.NS", "1y", sample)
    W._save_cache("A.NS", "2y", sample)
    W._save_cache("B.NS", "1y", sample)
    W._save_cache("A.NS", "1y", sample.iloc[:2])

    assert len(W._load_cache("A.NS", "1y")[0]) == 2
    assert len(W._load_cache("A.NS", "2y")[0]) == 5
    assert len(W._load_cache("B.NS", "1y")[0]) == 5


# ══════════════════════════════════════════════════════════════
# price basis
# ══════════════════════════════════════════════════════════════
def test_history_is_prices_as_traded(tmp_db, sample, monkeypatch):
    """Levels are compared with the actual close, so dividends must not shift them."""
    asked = []

    def fake(ticker, **kw):
        asked.append(kw.get("auto_adjust"))
        return sample.assign(**{"Adj Close": 1.4})

    monkeypatch.setattr(W.yf, "download", fake)
    df = W.fetch_data("TEST.NS", "1y")
    assert asked == [False]
    assert df["Close"].tolist() == [1.5] * 5


def test_cache_from_an_older_version_is_dropped_once(tmp_db, sample):
    import sqlite3
    W._save_cache("TEST.NS", "1y", sample)
    con = sqlite3.connect(tmp_db)
    con.execute("PRAGMA user_version = 0")  # every cache before CACHE_VERSION existed
    con.commit()
    con.close()

    assert W._load_cache("TEST.NS", "1y") is None
    W._save_cache("TEST.NS", "1y", sample)
    assert W._load_cache("TEST.NS", "1y") is not None


# ══════════════════════════════════════════════════════════════
# blank latest close
# ══════════════════════════════════════════════════════════════
@pytest.mark.parametrize("quote_day, closes", [
    ("2026-01-05", [1.5] * 4 + [1.7]),  # the quote proves the close
    ("2026-01-04", [1.5] * 4),          # it does not: the bar is left out
])
def test_blank_latest_close(tmp_db, sample, monkeypatch, capsys, quote_day, closes):
    """Dropping the bar and caching the rest as fresh hid the latest session for a day."""
    from types import SimpleNamespace
    raw = sample.copy()
    raw.loc[raw.index[-1], "Close"] = float("nan")
    at = pd.Timestamp(f"{quote_day} 16:00", tz="America/New_York")
    meta = {"exchangeTimezoneName": "America/New_York", "regularMarketPrice": 1.7,
            "regularMarketTime": at, "currentTradingPeriod": {"regular": {"end": at}}}
    monkeypatch.setattr(W.yf, "download", lambda *a, **k: raw)
    monkeypatch.setattr(W.yf, "Ticker",
                        lambda t: SimpleNamespace(history=lambda **k: raw, history_metadata=meta))

    assert W.fetch_data("TEST", "1y")["Close"].tolist() == closes
    filled = len(closes) == 5
    assert ("No close yet for 2026-01-05" in capsys.readouterr().out) is not filled

    df, age = W._load_cache("TEST", "1y")
    assert df["Close"].tolist() == closes
    assert (age < 1.0) is filled  # a short result is kept, but never served as current
