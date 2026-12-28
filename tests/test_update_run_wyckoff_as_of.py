"""A Wyckoff read that ends before the priced session says so (task:b1d127d8)."""
import pandas as pd
import pytest

from stock_tracker.utils import update_run as ur
from stock_tracker.utils.db_init import init_db

PRICE = {"date": "2026-12-24", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10,
         "written_to_price_history": True}


@pytest.mark.parametrize("as_of, warns", [("2026-12-23", True), ("2026-12-24", False)])
def test_wyckoff_warning(monkeypatch, tmp_path, as_of, warns):
    cfg = {"db_path": str(tmp_path / "t.db"), "yf_ticker": "T", "exchange": "XX"}
    frame = pd.DataFrame({"Close": [1.5]}, index=pd.to_datetime(["2026-12-24"]))
    monkeypatch.setattr(ur, "load_config", lambda s: cfg)
    monkeypatch.setattr(ur, "init_db", lambda p: init_db(p))
    monkeypatch.setattr(ur, "update_price", lambda *a: PRICE)
    monkeypatch.setattr(ur, "_history_with_quote", lambda *a: frame)
    monkeypatch.setattr(ur, "fetch_wyckoff", lambda *a: {"as_of": as_of})
    monkeypatch.setattr(ur, "write_wyckoff", lambda *a: {"written": False, "result": {}})
    for fn in ("update_fib", "update_dma", "fetch_vpoc", "write_vpoc", "confidence_signals", "compute_weekly_signal"):
        monkeypatch.setattr(ur, fn, lambda *a, **k: {})
    monkeypatch.setattr(ur, "diff_and_flag", lambda **k: {"flags": []})
    assert ("warning" in ur.update_run("t")["wyckoff"]) is warns
