"""STOCK_TRACKER_HOME moves every default path; unset, nothing moves.

Paths are resolved at import, so each case runs in a fresh interpreter.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import matplotlib
import pytest

REPO = Path(__file__).resolve().parent.parent

PROBE = """
import json, sys
sys.path.insert(0, "wyckoff_analyzer")
from stock_tracker.utils import (chart_tools, commodity_prices, db_init, factor_snapshots,
    fii_dii, graph_metrics, live_store, tool_logging, watch_next_store)
import wyckoff_accumulation_analyzer as wy
out = {
    "chart": chart_tools.DEFAULT_DB_PATH,
    "commodity": commodity_prices.DEFAULT_COMMODITY_DB,
    "factor": factor_snapshots.DEFAULT_DB,
    "fii_dii": fii_dii.DEFAULT_FII_DII_DB,
    "graph_metrics": str(graph_metrics.DEFAULT_DB),
    "graph_metrics_fii": str(graph_metrics.FII_DII_DB),
    "tool_log": tool_logging.DEFAULT_TOOL_LOG_DB,
    "watch_next": str(watch_next_store.DEFAULT_DB),
    "backup": str(watch_next_store.BACKUP_DIR),
    "configs": str(db_init.CONFIG_DIR),
    "live_configs": str(live_store.CONFIG_DIR),
    "wyckoff_cache": wy.DB_PATH,
}
print(json.dumps(out))
"""


skip_matplotlib_probe = pytest.mark.skip(
    reason="PROBE imports matplotlib; remove this mark to check the default paths after changing one")


def _run(code: str, tmp_path: Path, tracker_home: Path | None) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("STOCK_TRACKER_HOME", "WATCH_NEXT_DB")}
    env["HOME"] = str(tmp_path / "user")
    # An empty HOME has no matplotlib font cache, and rebuilding it takes ~23s per run.
    env["MPLCONFIGDIR"] = matplotlib.get_cachedir()
    if tracker_home:
        env["STOCK_TRACKER_HOME"] = str(tracker_home)
    return subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env, check=True,
                          capture_output=True, text=True).stdout


@skip_matplotlib_probe
def test_every_default_path_is_under_the_home(tmp_path):
    root = (tmp_path / "home").resolve()
    paths = json.loads(_run(PROBE, tmp_path, root))
    outside = {k: v for k, v in paths.items() if not Path(v).is_relative_to(root)}
    assert outside == {}


@skip_matplotlib_probe
def test_unset_keeps_the_existing_locations(tmp_path):
    paths = json.loads(_run(PROBE, tmp_path, None))
    user = str(tmp_path / "user")
    assert paths["fii_dii"] == "~/project-companion/data/fii_dii.db"
    assert paths["watch_next"] == f"{user}/project-companion/data/watch_next.db"
    assert paths["backup"] == f"{user}/Library/Mobile Documents/com~apple~CloudDocs/Databases"
    assert paths["configs"] == str(REPO / "stock_tracker" / "configs")
    assert paths["wyckoff_cache"] == str(REPO / "wyckoff_analyzer" / ".wyckoff_cache.db")


def test_empty_home_is_ready_for_the_example_stock(tmp_path):
    root = (tmp_path / "home").resolve()
    code = """
from stock_tracker.utils import db_init, live_store
cfg = db_init.load_config("example")
db = db_init.init_db(cfg["db_path"])
db_init.read_prior_state(db)
live_store.put("example", {"as_of": "2026-01-01"})
print(cfg["db_path"])
"""
    out = _run(code, tmp_path, root).strip()
    assert out == str(root / "data" / "template_stock.db")
    for name in ("data/template_stock.db", "data/watch_next.db", "backup", "configs/example.json"):
        assert (root / name).exists(), name
    assert not (tmp_path / "user" / "project-companion").exists()
    assert not (tmp_path / "user" / "Library" / "Mobile Documents").exists()


def test_new_home_reports_a_missing_live_row_not_a_missing_db(tmp_path):
    code = """
from stock_tracker.utils import live_store
try:
    live_store.read("example")
except live_store.LiveStoreError as e:
    print(e)
"""
    assert "no live row for example" in _run(code, tmp_path, tmp_path / "home")
