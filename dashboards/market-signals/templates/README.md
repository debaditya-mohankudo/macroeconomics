# Market Signals tiles

`tiles.json` lists the six tiles of the Market Signals Mac app (`~/workspace/mac_app/market_signals`): label, owning
graph, run skill, `stale_days` (days before the tile turns Stale, from its cadence; default 3) and an optional
`extra` {label, field} line.

Values are not stored here. Each graph's watch_next carries a top-level `tile` object, set by its run:
{dir up|down|flat|warn, arrow, label, big, chg, bar, bar_mid, stats [[label, value]], watch, meta}. The app shows
all of it except `bar` and `bar_mid`.

The app reads `uv run python -m stock_tracker.utils.market_tiles` (JSON), which works out Fresh / Stale / No data
when it is called. There is no published page to update after a run.
