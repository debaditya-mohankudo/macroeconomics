"""
The MCP tools that read Wyckoff events, run through the real analyzer.

The tools index event dicts by key and turn any exception into
{"status": "error"}, so a key the analyzer does not emit fails only at run
time. Hand-written event dicts would hide that: only the price fetch is
stubbed here, with the frozen HAPPSTMNDS.NS slice, which has an SC, an AR and
a spring.
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from stock_tracker import mcp_server
import wyckoff_accumulation_analyzer as W

FIXTURE = Path(W.__file__).parent / "tests/fixtures/HAPPSTMNDS_NS_2y.csv"


@pytest.fixture(autouse=True)
def frozen_prices(monkeypatch, tmp_path):
    df = pd.read_csv(FIXTURE, index_col="Date", parse_dates=True)
    monkeypatch.setattr(W, "fetch_data", lambda *a, **k: df)
    monkeypatch.setattr(W, "OUTPUT_DIR", tmp_path)


def test_get_support_resistance():
    out = mcp_server.get_support_resistance("HAPPSTMNDS.NS")
    assert out["status"] == "success", out
    assert out["support"] == {
        "price": 334.77, "date": "2026-03-10T00:00:00",
        "volume_multiple": 30.8, "type": "Selling Climax",
    }
    assert out["resistance"] == {
        "price": 449.95, "date": "2026-03-11T00:00:00", "type": "Automatic Rally",
    }


@pytest.mark.parametrize("tool", ["analyze_accumulation", "get_support_resistance", "check_spring_or_sos"])
def test_wyckoff_tools_succeed_and_serialize(tool):
    out = getattr(mcp_server, tool)("HAPPSTMNDS.NS")
    assert out["status"] == "success", out
    json.dumps(out)
