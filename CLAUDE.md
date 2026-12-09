# stock-tracker-mcp

Config-driven Wyckoff thesis tracker. See `README.md` for architecture.

## Response format

The terminal renders bullet lists tightly. Put a blank line between bullet
items and between bold-labelled sections so they don't run together; don't
pack long bold-labelled bullets back to back.

## Running Python

Always run Python through `uv run` (`uv run python ...`, `uv run pytest -q`), never bare
`python`/`python3`: the system interpreter is older and scripts such as
`scripts/merge_graphs.py` fail on it with a `TypeError` at import.

## Where things are (read on demand)

| need | doc |
|---|---|
| a living-graph run (`/india-market-open-signal`, `/fed-rate-hike-odds`, ...) | `docs/graph_run_card.md` (runbook); on demand: `docs/graph_vault_notes.md` (your row), `docs/graph_run_protocol.md` (reference) |
| the `/stock-tracker` methodology | `docs/methodology/`, reached via `next_step` doc_ref anchors: `00-overview.md` (config, prior state, price), `10-wyckoff.md`, `20-signals.md` (delivery %, sector RS, fib, DMA, VPOC, shareholding, quarterly), `30-confidence.md` (diff/flag, score, checkpoint, output), `40-precedents.md`, `50-hard-rules.md` |
| pulling data from nseindia.in in Safari | `docs/nse_navigation.md` -- read before improvising a new NSE Safari flow |
| FII/DII daily capture, participant OI, option-chain snapshots, classifier decision log | `docs/data_capture.md` |
| calendar vs reminders, ambient 7-day / 30-day reads | `docs/calendar_reminders.md` |
| ontology graphs, `merge_graphs.py` / `graph_explore.py`, the run skills, watch_next store | `docs/ontology_guide.md`; per-graph index in `ontology/README.md` and `stock_knowledge_graphs/README.md` |

## Configs

Stock configs are canonical in this repo at `stock_tracker/configs/<slug>.json`
— not under `~/project-companion/data/stock_configs/` (a stale path that
used to appear in the skill and MCP docstrings; both have been corrected,
see `.claude/skills/stock-tracker/SKILL.md` and `stock_tracker/mcp_server.py`).
Each config's own `db_path` field still points at `~/project-companion/data/<slug>.db`
— only the config *file* location moved into this repo.

This repo holds no personal data: no holdings, share counts, average prices,
stops, net worth or notes about the user's own money, in configs, graphs,
skills or docs.

## `mac stock` tracker verbs

`stock_tracker/mcp_server.py` is reached through the `mac stock` CLI
(cli-graph), not as a session MCP server. `mac stock db_init_state <slug>`
and `mac stock update_run <slug>` cover the mechanical
parts of a `/stock-tracker` pass (prior-state load, live price fetch,
Wyckoff phase, fib levels). Prefer these over hand-rolled bash/python for
that portion of a run — delivery %, news, sector context, shareholding, and
the thesis checkpoint/vault write still need the manual skill steps.

## Rules that hold in every session

- **Graph files are hand-formatted.** Never re-serialize an `ontology/` or
  `stock_knowledge_graphs/` JSON with `json.dump(indent=2)`. `watch_next`
  is not in the graph JSON: it is append-only rows in
  `~/project-companion/data/watch_next.db`
  (`uv run python -m stock_tracker.utils.watch_next_store show|put|history`).

- **Dated market catalysts go on the calendar; timed to-dos go to Reminders.**
  `mac calendar add_event --calendar market-watch ...` (always pass
  `--calendar market-watch`; the default `Work` calendar does not exist),
  and `mac reminders create --list market-watch-reminders --due-date YYYY-MM-DDTHH:MM:SS ...`.
  Do this proactively in a run, and replace or update an entry when its date
  moves. Before market analysis, read the next 7 days of `market-watch`
  events and the next 30 days of open reminders. Details are in
  `docs/calendar_reminders.md`.

- **An ontology change is a commit.** The ontology files and
  `.claude/skills/stock-tracker/stock-tracker-domain.json` (the skill's closed
  vocabulary) are tracked. Run `uv run python scripts/merge_graphs.py --validate <files>` and commit
  them on their own.

## Memory

Cross-session memory lives in `~/.claude/MEMORY.sqlite`, shared across projects. Use the `mac memory` commands (via Bash) to read/write it — the `add-memory` skill to save or update (not a bare `mac memory add`), `mac memory search` to recall. Tag entries with domain `stock-tracker-mcp` for this project.

Most of the work here is thesis tracking, market analysis and ontology
building, not software engineering, so save memories proactively: after any
non-trivial analysis, decision or piece of user feedback, not only when code
lands. Search memory before analysing a stock, sector or ontology domain that
a prior session covered. A graph run's daily read goes to the vault, not
memory (see `docs/graph_run_card.md`).

## Concept store

`concept_store/concepts.json` holds architectural concepts for this repo
(JSON format, not SQLite) — module-level facts, contracts, and invariants
that aren't obvious from a cold read of the code. Use the
`update-concept-store` skill to reconcile it after a change (pass the
repo's absolute path as `repo` when using the `mcp__taskfw__concept__*`
tools directly — the bare repo name doesn't resolve). Use `extract-concepts`
to seed/refresh it wholesale. It's tracked in git, so an update needs its
own commit/staging like any other change.

## Moved out

- `scripts/vault_file_log.py` (the vault file log behind `mac vault_log`) moved to cli-graph's
  `mac/vault_file_log.py` on 2026-11-25 (task:371976dd). The log is a vault tool, not a
  stock-tracker one; cli-graph already owned every caller. Don't re-add it here.
