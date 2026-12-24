---
name: stock-tracker
description: Use when asked to "update <ticker> tracker", "run the <ticker> daily check", or to start tracking a new stock. Thesis monitor for NSE/BSE and US stocks -- one config file per stock -- keeping a running log (price, Wyckoff phase, delivery %, shareholding, news) in SQLite. Takes the slug of a stock config as its argument.
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/scripts/preflight.sh *)
---

# Stock Tracker

Diagnostic only: this never recommends buying or selling.

## Paths

- Plugin code: `${CLAUDE_PLUGIN_ROOT}`. The methodology docs write it as `<plugin>`.
- Your configs and databases: `~/.stock-tracker/` (or `$STOCK_TRACKER_HOME`).
  Configs are `configs/<slug>.json`.
- Run Python as `cd "${CLAUDE_PLUGIN_ROOT}" && uv run python ...`.

## Pre-flight (already run)

The output below is the investor block (open the report with it; the
confidence score is only a "not predictive" footnote), the prior state, a first `next_step` and the `live` block.
`update_run` has not run.

!`${CLAUDE_PLUGIN_ROOT}/scripts/preflight.sh "$ARGUMENTS"`

## Goal

For the stock named by `<slug>`, determine what stage of Wyckoff accumulation
or distribution it is in, whether independent data (price structure, settled
delivery, disclosed ownership, fundamentals, sector context) corroborates that,
and whether the standing thesis (`thesis_mode`) still holds. Surface only what
changed since the last run. A quiet day is a valid result.

- `${CLAUDE_SKILL_DIR}/stock-tracker-domain.json` is the vocabulary: what each
  signal means and how it bears on the others.
- `${CLAUDE_SKILL_DIR}/stock-tracker-process-domain.json` is one reasonable step
  order. The `next_step` MCP tool walks it against the config and prior state.
- `${CLAUDE_PLUGIN_ROOT}/docs/methodology/` holds the reading rules per signal
  (`00-overview.md`, `10-wyckoff.md`, `20-signals.md`, `30-confidence.md`,
  `40-precedents.md`, `50-hard-rules.md`).

The mechanical steps are tools of this plugin's MCP server: `db_init_state`,
`update_run`, `update_delivery`, `update_fno`, `update_short_volume`,
`sector_relative_strength`, `signal_weight_table`, `classify_announcements`,
`next_step`, each taking the slug.

The `live` block is the latest human-readable summary of the thesis, rewritten
each run:

```bash
cd "${CLAUDE_PLUGIN_ROOT}" && uv run python -m stock_tracker.utils.live_store show <slug>
cd "${CLAUDE_PLUGIN_ROOT}" && uv run python -m stock_tracker.utils.live_store put <slug> -   # JSON on stdin
```

Its fields: `as_of`, `wyckoff_phase`, `wyckoff_score`, `bull_case_intact`,
`confidence_score`, `confidence_summary`, `next_watch`. Write it when you write
`thesis_checkpoints` (Step 7).

## Judge the stock through its own graph

Wyckoff says what the price is doing. What the company is worth watching for
comes from its own knowledge graph: what drives its earnings and multiple, and
what threatens them. Every run has one (the pre-flight prints it, `NONE` or
`INVALID`). Without it, do Step 3d before judging anything: take a shipped graph
from `${CLAUDE_PLUGIN_ROOT}/stock_knowledge_graphs/` if `meta.title` is this
company, else build one from cited sources. Under the graph the pre-flight prints
its last `watch_next`, the view recorded by an earlier run: read the two together,
and do not call something missing or new if `watch_next` already has it.

In the report and in `confidence_summary` and `bull_case_intact`:

- Go through the drivers this run has evidence on, as a table: driver, what it
  moves, this run's evidence with date and source, and whether it holds, is
  weakened or has no new evidence.
- State the thesis in those drivers' terms. "Wyckoff is in Phase B" alone is not
  a verdict on the company.
- The graph adds no score and no price target. A driver with no evidence this run
  says so.
- If a graph could not be built (no web access, no primary source), say
  "fundamentals not assessed: no company graph" and report the price read only.

## Tell the user as you go

A run can take minutes. Say at the start what this one involves: a routine check,
or a first run that must also set up the config or build the company graph (much
slower, because it reads filings). Then write one plain line when each of these
finishes, with its result, before starting the next:

1. Setup: config created, graph found or built (number of drivers, as-of date).
2. Price read: last settled close and date, Wyckoff phase.
3. Data updates: what was written (delivery, F&O, sector strength) and what was
   unavailable.
4. News and filings: how many new items, and the one that matters most.
5. Recorded: the checkpoint and `live` block are saved.

Skip a line whose step did not run. Say so at once when a source fails or a step
is waiting on slow web reads. These lines are progress only: no step ids or tool
names, and no verdict before the report.

## Invocation

```
/stock-tracker:stock-tracker <slug>
```

A run is keyed to the trading date it analyses, so a weekend or pre-open run
belongs to the last session.

## Hard rules

Read `docs/methodology/50-hard-rules.md` before writing anything. The load-bearing ones:

- Never write an intraday price to `price_history`, only the settled close.
- Never issue buy or sell recommendations.
- Never compute the confidence score from price and technicals alone, and never
  average an omitted signal in as a neutral 50.
- Never fabricate a value a source does not give. Say it is unavailable.

## Adding a stock

Copy `~/.stock-tracker/configs/example.json` to `<slug>.json` and follow
"Adding a new tracked stock" in `50-hard-rules.md`, including its company
graph (Step 3d).
