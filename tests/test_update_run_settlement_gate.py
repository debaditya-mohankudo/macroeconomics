"""A mid-session run reports derived values but saves none of them (task:4f0512a1)."""
import numpy as np
import pandas as pd
import pytest

from stock_tracker.utils import update_run as ur
from stock_tracker.utils.db_init import init_db

TABLES = ("wyckoff_state", "fib_levels", "dma_levels", "vpoc_state")


@pytest.mark.parametrize("settled, rows", [(False, 0), (True, 1)])
def test_derived_rows_follow_the_price_row(monkeypatch, tmp_path, settled, rows):
    path = str(tmp_path / "t.db")
    close = np.linspace(100.0, 160.0, 260)
    frame = pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1, "Close": close, "Volume": 1000.0},
                         index=pd.bdate_range(end="2026-12-28", periods=260))
    price = {"date": "2026-12-28", "open": 160.0, "high": 161.0, "low": 159.0, "close": 160.0,
             "volume": 1000, "written_to_price_history": settled}
    monkeypatch.setattr(ur, "load_config", lambda s: {"db_path": path, "yf_ticker": "T", "exchange": "NASDAQ"})
    monkeypatch.setattr(ur, "update_price", lambda *a: price)
    monkeypatch.setattr(ur, "_history_with_quote", lambda *a: frame)
    monkeypatch.setattr(ur, "fetch_wyckoff", lambda *a: {
        "phase": "Accumulation-B", "score": 50, "confidence": 50, "support_level": 100.0,
        "resistance_level": 161.0, "notes": "", "as_of": "2026-12-28"})
    monkeypatch.setattr(ur, "update_short_volume", lambda *a: {"written": False, "result": {}})

    out = ur.update_run("t")

    db = init_db(path)
    assert {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES} == dict.fromkeys(TABLES, rows)
    assert [out[k]["written"] for k in ("wyckoff", "fib", "dma", "vpoc")] == [settled] * 4
    assert out["fib"]["result"]["swing_high"] == 161.0 and out["dma"]["result"]["dma_200"]
    assert ("not saved" in out.get("warning", "")) is not settled
