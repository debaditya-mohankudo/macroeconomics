# Market Signals dashboard templates

- `index.html`: page template (six signal tiles).
- `tiles.json`: tile spec (`stale_days` = days before the pill turns Stale, from the tile's cadence; default 3; label, owning graph, run skill, optional `extra` {label, field} line).

Values are not stored here; each run fills its tile with value, date and source.

Published artifact: the script also writes `dashboards/market-signals/artifact_index.json` (gitignored), the
artifact's `files/index.html` document. Each graph's watch_next carries a top-level `tile` object
({dir up|down|flat|warn, arrow, label, big, chg, bar, bar_mid, stats [[label, value]], watch, meta}); the run
sets it, the script computes the date pill (Fresh / Stale Nd). `takeaway` in `tiles.json` is the hand-written
header sentence. Push: `PYTHONPATH=. uv run python scripts/fill_market_tiles.py`, then ArtifactData `update`
(collection `files`, doc_id `index.html`, `file_path` = that json, `if_version` = current version).

Terminal view (age computed when shown; `s` then `y` runs the tile's skill in Claude Code, which writes data): `uv run python -m stock_tracker.market_tui`. Arrows move, Enter opens a tile, Esc goes back, `r` reloads, `q` quits.
