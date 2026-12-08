"""A plug whose owner graph is DEAD can still have a live data series in
graph_metrics.db (comex_futures_positioning: load-cot writes it weekly under
gold-price-domain.json). plug status must point a run at that store, not tell
it to source the node by hand (task:563de9b3)."""
import importlib.util
from datetime import date, timedelta
from pathlib import Path

from stock_tracker.utils import graph_metrics as gm

_spec = importlib.util.spec_from_file_location(
    "merge_graphs", Path(__file__).resolve().parent.parent / "scripts" / "merge_graphs.py")
mg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mg)


def _row(con, node, as_of):
    gm.upsert(con, [dict(graph_file="ontology/gold-price-domain.json", node_id=node, metric="noncomm_net",
                         as_of=as_of, value=1.0, unit="contracts", source="cftc", confidence="primary")])


def test_store_newest_reports_latest_row_per_node(tmp_path):
    db = tmp_path / "m.db"
    con = gm.init_db(db)
    _row(con, "comex_futures_positioning", "2026-11-24")
    _row(con, "comex_futures_positioning", "2026-12-01")
    out = mg._store_newest(["comex_futures_positioning", "gold_etf_flows"], db)
    assert out == {"comex_futures_positioning": ("2026-12-01", "ontology/gold-price-domain.json")}


def test_store_newest_without_db_is_empty(tmp_path):
    assert mg._store_newest(["x"], tmp_path / "missing.db") == {}


def test_dead_line_names_live_store(tmp_path):
    db = tmp_path / "m.db"
    con = gm.init_db(db)
    recent = (date.today() - timedelta(days=5)).isoformat()
    _row(con, "comex_futures_positioning", recent)
    _row(con, "gold_etf_flows", "2026-01-01")
    lines = mg._dead_node_lines(["comex_futures_positioning", "gold_etf_flows", "forced_deleveraging"], 21, db)
    assert any("comex_futures_positioning" in l and "store live" in l and "graph_metrics get" in l for l in lines)
    assert any("gold_etf_flows" in l and "source it yourself" in l for l in lines)
    assert any("forced_deleveraging" in l and "source it yourself" in l for l in lines)
