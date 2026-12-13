"""
Stock-tracker DB bootstrap + prior-state reader (skill Steps 0-1).

Usage:
    python -m stock_tracker.utils.db_init <slug>

Loads stock_tracker/configs/<slug>.json (this repo is the canonical source
for configs -- the databases themselves stay wherever each config's
db_path points, typically ~/project-companion/data/), applies schema.sql
to the config's db_path (creating the DB if needed), then prints the config
and the latest row from every table as JSON — the baseline every later step
in the /stock-tracker run diffs against.
"""

import json
import os
import sqlite3
import sys
from pathlib import Path

from stock_tracker.utils import home

CONFIG_DIR = home.config_dir()
SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "schema" / "schema.sql"


def load_config(slug: str) -> dict:
    cfg_path = CONFIG_DIR / f"{slug}.json"
    if not cfg_path.exists():
        raise FileNotFoundError(f"No config at {cfg_path}")
    with open(cfg_path) as f:
        cfg = json.load(f)
    if cfg.get("db_path"):
        cfg["db_path"] = home.db_path_for(cfg["db_path"])
    return cfg


def init_db(db_path: str) -> sqlite3.Connection:
    db_path = os.path.expanduser(db_path)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA_PATH.read_text())
    db.commit()
    return db


def read_prior_state(db: sqlite3.Connection) -> dict:
    db.row_factory = sqlite3.Row

    def latest(table: str, order_col: str) -> dict:
        row = db.execute(
            f"SELECT * FROM {table} ORDER BY {order_col} DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else {}

    prior_news_date = (db.execute("SELECT MAX(date) FROM news_events").fetchone() or (None,))[0]

    return {
        "prior_price": latest("price_history", "date"),
        "prior_wyckoff": latest("wyckoff_state", "date"),
        "prior_fib": latest("fib_levels", "date"),
        "prior_dma": latest("dma_levels", "date"),
        "prior_vpoc": latest("vpoc_state", "date"),
        "prior_delivery": latest("delivery_data", "date"),
        "prior_fno": latest("fno_data", "date"),
        "prior_shareholding": latest("shareholding", "quarter"),
        "prior_news_date": prior_news_date,
        "prior_checkpoint": latest("thesis_checkpoints", "date"),
        # quarter must be written as FY<yy>-Q<n> (e.g. "FY27-Q1"), never
        # Q<n>FY<yy> -- the latter doesn't sort chronologically as a string
        # (see stock-tracker skill's hard rules). Ordering by report_date
        # instead used to be this function's workaround, but report_date is
        # frequently NULL (not always available from the source filing) --
        # quarter is the primary key and always populated, so it's the more
        # reliable sort column now that its format is canonicalized.
        "prior_quarterly": latest("quarterly_results", "quarter"),
        "prior_forecast": latest("analyst_forecasts", "date"),
        "prior_sector_forecast": latest("sector_forecasts", "quarter"),
    }


def brief_state(cfg: dict, state: dict) -> dict:
    """Config + prior state without the long text a routine run does not need:
    management prose, and a checkpoint trigger that repeats the config's."""
    cfg, state = dict(cfg), dict(state)
    omitted = []
    mgmt = cfg.get("management")
    if mgmt:
        cfg["management"] = {"last_reviewed": mgmt.get("last_reviewed")}
        omitted.append("config.management (read the config file if news touches management or governance)")
    ckpt = dict(state.get("prior_checkpoint") or {})
    if ckpt.get("invalidation_trigger") and ckpt["invalidation_trigger"] == cfg.get("invalidation_trigger"):
        ckpt["invalidation_trigger"] = "same as config.invalidation_trigger"
        state["prior_checkpoint"] = ckpt
    return {"config": cfg, **state, "_omitted": omitted}


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--brief"]
    brief = len(args) < len(sys.argv) - 1
    if len(args) != 1:
        print("Usage: python -m stock_tracker.utils.db_init <slug> [--brief]", file=sys.stderr)
        sys.exit(1)

    slug = args[0]
    cfg = load_config(slug)
    db = init_db(cfg["db_path"])
    state = read_prior_state(db)
    db.close()

    if brief:
        print(json.dumps(brief_state(cfg, state), separators=(",", ":"), default=str))
    else:
        print(json.dumps({"config": cfg, **state}, indent=2, default=str))


if __name__ == "__main__":
    main()
