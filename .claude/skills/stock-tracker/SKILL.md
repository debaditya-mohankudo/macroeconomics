---
name: stock-tracker
description: Use this skill when asked to "update <ticker> tracker", "run the <ticker> daily check", or when invoked by a daily cron job for a tracked equity position. Generic thesis monitor -- one skill, one config file per stock -- maintaining a running log (price, Wyckoff phase, shareholding, news) in SQLite, with an at-a-glance `live` block held in the watch_next SQLite DB (not the config file). Requires args=<slug> naming a config in ~/workspace/stock-tracker-mcp/stock_tracker/configs/.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/stock_preflight.sh *)
updated: 2026-12-24
---

# Stock Tracker (generic)

## Pre-flight (already run)

The output below covers Steps 0-1 (prior state), a first `next_step`, the
`live` block, the `knowledge_graph` `watch_next`, the vault note listing,
the 7-day calendar, the reminders and the investor block. Don't rerun those unless a step says
FAILED; continue with `next_step <slug> --done step_0 step_1`. The prior state
is brief: `_omitted` names what was left out. `update_run` has not run.

!`${CLAUDE_PROJECT_DIR}/scripts/stock_preflight.sh "$ARGUMENTS"`

## Goal

For the stock named by `<slug>`, determine what stage of Wyckoff
accumulation or distribution it is currently in, whether that read is
corroborated across independent data domains (price structure, settled
delivery, disclosed ownership, fundamentals, sector context), and whether
the standing thesis (`thesis_mode` in the config) still holds. Surface only
what *changed* since the last run — not a full re-dump. A quiet day is a
valid result.

**Lead with what a holder needs.** The report opens with the investor block
(`uv run python -m stock_tracker.utils.investor_view <slug>`): downside
to each trigger, valuation, next results date, price stress and the age of the
read. The confidence score goes last, as a footnote marked "not predictive": it
showed no link to later returns (`docs/methodology/30-confidence.md`, Step 6b and
Output).

How you get there is yours to work out each run, from two sources:

- **`stock-tracker-domain.json`** (same directory) — the vocabulary: what
  each signal is, and its typed relationship to the others (`precedes`,
  `corroborates`, `contradicts`, `calibrates`, `determines`). Read it to
  know what a signal means and how it bears on the others, not as a
  checklist to walk in order.
- **The stock's own config** at
  `~/workspace/stock-tracker-mcp/stock_tracker/configs/<slug>.json`, plus
  its prior state in the SQLite DB at the config's `db_path` — this tells
  you what's specific to *this* stock: `thesis_mode` (which schematic
  applies), whether a `sector` block exists, whether `accumulation_trigger`
  applies, what `watch_level`/`invalidation_trigger` it's defending, its
  `perspective` on why generic assumptions might not fully apply, and what
  the last run already established.

Each stock also has a **`live` block** — the run-to-run human-readable
record of where the thesis stands, overwritten wholesale each run (there is
no vault daily note; this block replaces it). It lives in the `live` table of
`~/project-companion/data/watch_next.db`, not in the config JSON: read it with
`uv run python -m stock_tracker.utils.live_store show <slug>` and write it with
`... live_store put <slug> <file.json>` (`-` reads stdin). A `put` appends a dated
row, so a run leaves no config diff and needs no git commit for it. Fields: `as_of` (date),
`wyckoff_phase`, `wyckoff_score`, `bull_case_intact`, `confidence_score`,
`confidence_summary` (the full run narrative — what moved the score, what
holds against it, why `bull_case_intact` landed where it did), and
`next_watch` (the single most important thing to check next run). Write it
at the same point you write `thesis_checkpoints` to the DB (Step 7). The DB
row is the append-only structured history (`bull_case_intact`,
`watch_items`, `invalidation_trigger`, `confidence_score`,
`confidence_breakdown` per date); the `live` block is the current snapshot
in prose, kept only for the latest run. Do not keep a hand-synced diff
between the two — the `live` block is regenerated from scratch each run.

A config may also carry an optional **`knowledge_graph`** field naming a
repo-relative file under `stock_knowledge_graphs/` — the fundamentals /
growth-prospects companion to this price-action tracker. When it is set and
the file exists, read its `watch_next` (the living, dated section, held in
the SQLite store, not the graph JSON:
`uv run python -m stock_tracker.utils.watch_next_store show <graph>.json`) before
the Step 6 synthesis: use it to tell a genuinely new catalyst from one the
standing thesis already frames, and to calibrate the confidence call
(Step 6b). If this run's findings materially diverge from what `watch_next`
records (stale `relative_strength`, a listed overhang that just triggered,
a filled gap), refresh that section with a `put` to the store (no git commit). Detail in `docs/methodology/20-signals.md`
Step 3d. The graph is fundamental vocabulary, the config + DB are the
technical read — read together, never conflated.

A config may also carry an optional **`vault_notes`** field
(`{"dir": ..., "run_note_pattern": ...}`) naming the Obsidian vault folder
where this stock's run notes are saved. At the start of a run, look in the
vault file log (never `mac vault list` or a file search: the vault is on iCloud
and file walks hang) for a note matching `run_note_pattern` for the run's
`trading_date`:

```bash
mac vault_log scan
mac vault_log recent --days 7 --kind created --limit 1000 \
  | tr '}' '\n' | /usr/bin/grep '<dir>/' | tail -20
```

If one exists, read it first (`mac vault read`) and build on it rather than
re-deriving what it already records; save the run's summary back to the same
note.

`stock-tracker-process-domain.json` (same directory) and
`docs/methodology/` are optional scaffolding, not a mandated sequence — a
suggested step order, tool bindings, and the detailed per-signal
reading rules / worked precedents, useful if you want a starting point or
to check your reasoning, but not something to walk mechanically. The **hard
rules below are not optional** — they encode real bugs this tracker has
hit before, not procedural preference.

## Invocation

```
/stock-tracker <slug>
```

`<slug>` names a file at `~/workspace/stock-tracker-mcp/stock_tracker/configs/<slug>.json`.
If no slug is given, list `~/workspace/stock-tracker-mcp/stock_tracker/configs/*.json`
and ask the user to pick.

**A run is keyed to the trading date it analyses, not the day it is run.** A
weekend, holiday or pre-open run resolves -- via
`stock_tracker.utils.trading_date.effective_trading_date()` -- to the last real
session, so it is a legitimate run for that session: `update_run`,
`update_delivery` and `update_fno` write under that date, and `next_step`
reports it as `trading_date` (with a `note` when it differs from the day you
run it). Do not skip these runs. What stops a duplicate is the already-covered
check: a `thesis_checkpoints` row already exists for that trading date, and
the walker then skips step 2 onward. If a run ever wrote a row under the wrong
date, delete it (`DELETE FROM price_history WHERE date='<bad-date>'`).
`trading_calendar.should_skip()` is still the holiday-list check behind that
resolution; update `NSE_HOLIDAYS_<year>` in that module at the start of each
calendar year (source: NSE's published trading holiday circular, cross-checked
via Zerodha/Groww's calendars).

---

## If you want a starting point

**Ask the graph what's next:** run `mac stock next_step <slug> --done <id> <id> ...`
at the start of a run and after each step. It walks
`stock-tracker-process-domain.json` against the config + prior DB state and
returns the `trading_date` the run is for, the next step, the tool to call (its `mcp_tool` name runs as
`mac stock <name> <slug>`), the `doc_ref` to read for the
manual part, and every skipped step with its gate reason. Steps that one
`update_run` call covers (2/4/4a/4c/4d) count as done together. A step
returned as `unresolved` means a gate it can't decide mechanically (quarter
staleness) — decide it yourself, then do the step or add its id to `done`.
Judgment steps (news, 3d, 5, 5b, 7) are still yours; the tool only orders and
gates them.

`stock-tracker-process-domain.json` has one reasonable step order, its
gating conditions, which `mac stock` verb (if any) covers each step, and what it
writes — `refers_to_term` on a step points at the matching concept in
`stock-tracker-domain.json` if the signal semantics need grounding. Use it
or don't; nothing requires the run to match it node-for-node. Its `doc_ref`
pointers lead into `docs/methodology/` for the per-signal reading rules,
the "only write if changed" thresholds, the "(context-only)" discipline,
and worked precedents — **`docs/methodology/40-precedents.md`** (P1
TCS/Infosys, P2 HDFC Bank, P3 Coforge) — which stay useful reference
regardless of what order you actually work in.

## Hard rules & adding a new stock

The full hard-rules list and the "Adding a new tracked stock" procedure
are in **`docs/methodology/50-hard-rules.md`**. The load-bearing ones:

- Never write an intraday (9:15 AM–3:30 PM IST) price read to `price_history` — only the settled close.
- Never issue buy/sell recommendations — every output here is diagnostic.
- Never lead with the confidence score or offer it as a reason to act; print it as the "not predictive" footnote.
- Never move the hard tier in `invalidation_trigger` without moving the config's `hard_level` with it.
- Never let a config's `watch_level` / `invalidation_trigger` drift from the `thesis_checkpoints` history — update the config file when the thesis level moves.
- Never write a recomputed-state row (`wyckoff_state`, `fib_levels`, `dma_levels`, `vpoc_state`) unless it meaningfully changed; `delivery_data` is the exception (one new point per run).
- Never compute the Step 6b score from price/technicals alone, and never average an omitted signal in as neutral 50.
- Never let the F&O positioning signal (Step 2c, `cfg["fno"]` configs only) lift the Step 6b score — it is drag-only, like `price_extension`; a counter-thesis near-month futures buildup can weigh the score down, a with-thesis one is context only.
- Never fabricate a value the source doesn't give (delivery baseline before 10 rows, a sector `outlook` with no real commentary, a Wyckoff step that hasn't printed).
- For `cfg["fno"]: true` configs only (a non-F&O stock has no expiry mechanics; if `fno` is unset, confirm against NSE's F&O lot-size list and set it in the config): never score that day's delivery/volume or F&O buildup as clean corroboration (or a clean unconfirmed-rally/drag flag) without first checking whether it's an NSE/BSE F&O expiry session (Tuesday for Nifty, Thursday for Sensex, monthly stronger than weekly) — expiry-day prints are routinely rollover/unwind mechanics; discount the signal toward omitted instead of scoring it either way, and note the caveat in the watch items. Missed on 2026-09-22 (paytm) before being added here; the same day it was also misapplied to happiest_minds, which is not F&O-listed, so check `fno` before discounting — check it proactively at Step 2b/2c/6b, not only when a number looks surprising.
- Never score a `knowledge_graph`'s `watch_next` as a signal (it is Step 3d context only), and a `watch_next` refresh is a `put` to the watch_next SQLite store (`uv run python -m stock_tracker.utils.watch_next_store put <graph>.json <file>`), not an edit to the graph JSON, so it needs no commit and never goes inside the tracker's config/DB commit.
