# macroeconomics

An interesting way to learn macroeconomics: pick a question, wire up the signals that should
answer it, then watch reality disagree.

These are [Claude Code](https://claude.com/claude-code) skills. Most keep a "living graph" of
causes and effects (`ontology/`) that is refreshed when new data lands. A config-driven stock
thesis tracker (Wyckoff analysis) sits alongside them.

This is a personal learning project, not investment advice.

## Skills

| Skill | What it asks |
|---|---|
| `/fed-rate-hike-odds` | Odds of a hike at the next FOMC meeting: inflation, jobs and Fed communication |
| `/fed-odds-ledger` | Pilot: Fed forecasts scored against Kalshi, judged only when something moves |
| `/dxy-rise-odds-signals` | Will the dollar index rise over the next month? |
| `/ai-capex-cycle-n-bubble` | Will AI infrastructure spend expand, stall or shrink, and what could trigger it? |
| `/gold-price-action` | Why gold is moving: real yields, dollar, positioning, ETFs, central banks |
| `/silver-price-action` | Silver's monetary and industrial sides, supply and inventories |
| `/gold-silver-correlation` | How tightly the two move together, with a 1-month Monte Carlo simulation |
| `/india-market-open-signal` | What overnight markets imply for Nifty's opening gap |
| `/us-market-open-signal` | The same for the S&P 500 |
| `/kospi-open-signal` | The same for Korea's KOSPI |
| `/fii-dii-flow-outlook` | What foreign and domestic institutions are buying and selling in India |
| `/index-inflows` | Where the money lands, by company size and sector |
| `/india-risk-regime` | Where large, mid and small caps sit between capitulation and euphoria |
| `/weekly-india-signal` | Was the week's move cash-backed, broad and externally supported? |
| `/nifty-kospi-pair-lens` | Are foreign investors rotating between India and Korea? |
| `/stock-tracker <slug>` | What changed in the thesis for one company |

## Setup

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```bash
git clone https://github.com/debaditya-mohankudo/macroeconomics.git ~/workspace/stock-tracker-mcp
cd ~/workspace/stock-tracker-mcp
uv sync
uv run pytest -q
```

Keep that folder name: several skills and docs refer to `~/workspace/stock-tracker-mcp`.
Claude Code picks the skills up from `.claude/skills/` when started in this folder.

## Dependencies on other projects

**The skills are not self-contained.** They were written for one Mac and its tooling.

| Dependency | Used for |
|---|---|
| [cli-graph](https://github.com/debaditya-mohankudo/cli-graph), which provides the `mac` command | Safari page reads, calendar, reminders, notes, memory, `mac stock` and `mac kospi` |
| [local-mac](https://github.com/debaditya-mohankudo/local-mac-skills-Claude-Code) | Mac integrations behind some of those commands; some docs call it directly |
| macOS with Safari, Calendar and Reminders | Data capture and dated follow-ups |
| An Obsidian vault | Run notes |
| `~/project-companion/data/` | SQLite databases for readings and tracker state. They are not in this repo |

Checked on a fresh clone with no `mac` command and an empty home folder:

| Works | Does not |
|---|---|
| The test suite | The dashboard tiles show "No data" until the databases exist |
| `scripts/merge_graphs.py --validate <graph.json>` | |
| `scripts/graph_explore.py --help` | |

`scripts/gold_silver_correlation.py` also runs without `mac`; it needs network access to Yahoo
Finance. The skills themselves were not tested without cli-graph.

Set `STOCK_TRACKER_HOME` to keep configs, databases, charts and backups under one
directory instead (`configs/`, `data/`, `backup/`); a new one is seeded with
`example.json`. See `stock_tracker/utils/home.py`.

## Stock tracker

Each company has one config in `stock_tracker/configs/<slug>.json`; start from `example.json`.
Its `db_path` names the SQLite database for that company (schema in `schema/schema.sql`). The
method is documented in `docs/methodology/`.

The Wyckoff analyzer (`wyckoff_analyzer/`) is also exposed as an MCP server, with tools such as
`analyze_accumulation`, `get_support_resistance` and `check_spring_or_sos`:

```bash
uv run python stock_tracker/mcp_server.py
```

## Layout

| Folder | Contents |
|---|---|
| `skills/` | The skill instructions |
| `ontology/` | Macro and market cause-and-effect graphs ([index](ontology/README.md)) |
| `stock_knowledge_graphs/` | Per-company graphs ([index](stock_knowledge_graphs/README.md)) |
| `stock_tracker/` | Tracker, configs, data loaders, MCP server |
| `scripts/` | Graph and dashboard tools |
| `docs/` | Run guides ([ontology guide](docs/ontology_guide.md)) and methodology |
