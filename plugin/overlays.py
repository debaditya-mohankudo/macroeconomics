"""Edits that turn this repo's files into the plugin's. Applied by scripts/build_plugin.py.

Each anchor must match, so a moved or reworded source line fails the build
instead of shipping the owner's version.

  SECTIONS  (file, start, end, new): replace from `start` up to, not including,
            `end` (end=None: to end of file).
  REPLACE   (file, old, new): replace every occurrence.
  PATTERNS  (regex, new): applied to every shipped text file.
"""

SIGNALS = "docs/methodology/20-signals.md"
RULES = "docs/methodology/50-hard-rules.md"
DOMAIN = "skills/stock-tracker/stock-tracker-domain.json"
PROCESS = "skills/stock-tracker/stock-tracker-process-domain.json"

SECTIONS = [
    ("stock_tracker/utils/home.py", '"""Where the tracker keeps', "from __future__",
     '''"""Where the tracker keeps its configs and data.

Everything the tracker writes, and its configs, are under ~/.stock-tracker, or
under STOCK_TRACKER_HOME when that is set (configs/, data/, backup/). A config's
own `db_path` is mapped to data/<file name>.

The modules that use this read it at import time, so set the variable before the
process starts. Importing creates the directories and, if there is no config
yet, copies example.json in.

CLI: python3 scripts/run.py -m stock_tracker.utils.home  (prints the config directory)
"""

'''),
    ("docs/methodology/00-overview.md", "```bash\nuv run python - <<'EOF'\nimport json, os", "Hold `cfg` in context",
     """```bash
cat ~/.stock-tracker/configs/<slug>.json
```

"""),
    (SIGNALS, "**Safari fallback for today's number.**", "Unlike Wyckoff/fib (only rewritten",
     """**If today's row is missing.** The archive file is sometimes not published
until well after close. Report delivery % as unavailable for the run; do not
estimate it.

"""),
    (SIGNALS, "**Pass 0 — NSE corporate announcements", "**Pass 3 — demand-driver sweep",
     """**Pass 0 — exchange announcements (first-party, before any news search).**
Fetch the company's NSE or BSE announcements and board-meeting notices, and its
investor-relations page, with `WebFetch`. NSE often refuses automated fetches:
if so, say the filing feed was not read. Never report "no announcement" for a
page you could not read.

**Passes 1 and 2 — web and news search.** Run every `cfg["news_queries"]` entry
plus `"<display_name> stock news"` with `WebSearch`, inline rather than through
a subagent. Check each result's publication date on the page itself:
aggregators re-date old stories. `uv run python -m stock_tracker.utils.ddg_news
"<query>" ...` is a fallback (it raises `DDGBlocked` when rate limited). Stop at
items at or before `prior_news_date` (or older than 48h if there is none); the
newest item reported sets the new `prior_news_date`.

"""),
    (SIGNALS, "**Merge Pass 0 + both DDG passes**", "For each result found:",
     """**Merge the passes**, skip any result whose URL is already in the seen log, and
classify each survivor inline (below). An exchange filing outranks a web report
of the same event.

**Catalyst gate — do not conclude "no catalyst" on a move of 3% or more.**
Search again with deal, M&A, stake and block-deal keywords and re-check the
announcements. Only then record "no catalyst found despite a targeted search".

"""),
    (SIGNALS, "## Step 3d — Knowledge-graph", "## Step 4a — Fibonacci",
     """## Step 3d — Company graph check (every run)

`cfg["knowledge_graph"]` names this company's graph: a shipped one
(`stock_knowledge_graphs/<file>`, relative to the plugin folder) or one built on
this machine (`~/.stock-tracker/knowledge_graphs/<slug>.json`). The graph is the
fundamentals vocabulary (what drives earnings power and the multiple); the config
and DB are the technical read. Read the two together and do not mix them. The
graph is never scored.

```bash
cd "<plugin>" && uv run python -m stock_tracker.utils.company_graph brief <knowledge_graph>   # drivers within two links of the outcome
cd "<plugin>" && uv run python -m stock_tracker.utils.company_graph check <knowledge_graph>
```

- Take each driver in the brief to this run's news, results and price data, and
  open the file for the nodes the evidence bears on.
- Its figures are a snapshot as of `meta.as_of`. Quote that date with any of
  them, and prefer this run's fresh data where the two disagree. A brief marked
  STALE means re-check any figure before using it.
- A catalyst the graph already frames is not new news.
- A graph may name other graphs that the plugin does not ship. Skip those.

### Building a graph for a company that has none

Write `~/.stock-tracker/knowledge_graphs/<slug>.json`, then set the config's
`knowledge_graph` to that path. Read a shipped graph of a comparable company for
the shape, but take no figure or claim from it.

- Sources are the company's own filings, results, presentations and calls, and
  exchange announcements, read in this session. Never write a figure from memory.
- `meta`: `title`, `as_of` (today), `built_by: "stock-tracker"`.
- `nodes`: `id`, `label`, `category`, `definition`, `source` (URL or filing) and
  `as_of`; `metric` when it states a number; optional `signal` (`growth_driver`,
  `tailwind`, `headwind`, `overhang`, `context`). `check` refuses a node without
  a source, numbers or not: "management sees no material impact" needs one too.
  The source must be a page or filing read this session that supports what the
  node says. For the price and the multiple, that is the quote or results used.
- Exactly the share price or market cap has `category: "outcome"`.
- `edges`: `from`, `to`, `relation` (`raises`, `lowers`, `determines`, `gates`,
  `pressures`), `mechanism` (how the link works; facts belong in a sourced node).
- Cover what this company's earnings and multiple depend on, including what
  would break the thesis. Leave out what you could not source.
- Run `check` and fix what it reports. Do not set the config to a graph that
  fails it. Tell the user the graph is new and unreviewed.

To refresh a built graph after new results, edit its file and re-run `check`.
Never edit a shipped graph: a plugin update replaces it. Copy it into
`~/.stock-tracker/knowledge_graphs/` first.

Then diff this run's view against the last one, which the pre-flight prints under
the company graph, and record it if it changed:

```bash
cd "<plugin>" && uv run python -m stock_tracker.utils.watch_next_store put <graph file name> -   # JSON on stdin
```

Fields: `updated`, `regime`, `growth_tailwind_now`, `overhang_overheat_now`,
`flags`. `put` only when something changed.

---

"""),
    (SIGNALS, "**Macro-benchmark check — do this before applying", "This context is inherently",
     """**Macro-benchmark check — do this before applying the flag rules below.** A
stock-level FII/DII delta can be market-wide rotation. Look up the market-wide
FII and DII net for the same quarter (`WebSearch`, naming the source). If the
stock's move is in line with it, read it as macro-driven; treat it as
stock-specific only when it goes against or well beyond the market flow. If the
market figure cannot be found, say the check was not made. See Precedent P2.

"""),
    (RULES, "Write `~/workspace/stock-tracker-mcp/stock_tracker/configs/<slug>.json`", "Do the actual price/Wyckoff read first",
     """Write `~/.stock-tracker/configs/<slug>.json` with the fields shown in
`example.json` in the same folder. No code changes are needed. Then give it its company
graph: set `knowledge_graph` to a shipped graph for this company, or build one
(Step 3d).

"""),
    (RULES, "- Do not treat a `knowledge_graph`'s `watch_next`", None,
     """- Do not treat a `knowledge_graph` or its `watch_next` as a scored signal or a
  standalone trigger (Step 3d).
- Do not edit a shipped graph file.
"""),
]

REPLACE = [
    *((f"stock_tracker/utils/{m}.py", "uv run python", "python3 scripts/run.py")
      for m in ("news_seen", "news_tools", "price_tools")),
    ("docs/methodology/00-overview.md", "They read configs from this\nrepo's `stock_tracker/configs/<slug>.json`",
     "They read configs from\n`~/.stock-tracker/configs/<slug>.json`"),
    ("docs/methodology/40-precedents.md", "Vault shows market-wide", "Monthly data shows market-wide"),
    ("stock_tracker/utils/watch_next_store.py", '"session", "vault", ', '"session", '),
    ("docs/methodology/00-overview.md", "Delivery %'s Safari fallback/backfill (Step 2b), news (Step",
     "News (Step"),
    (DOMAIN, "against the vault's market-wide", "against the market-wide"),
    (DOMAIN, "tracks the vault's market-wide", "tracks the market-wide"),
    (PROCESS, '"gated_by": "gate_has_knowledge_graph",', ""),
    (PROCESS, "Knowledge-graph watch_next check", "Company graph check"),
    (PROCESS, '{"from": "gate_has_knowledge_graph", "type": "gated_by", "to": "step_3d"},', ""),
    (PROCESS, "read the knowledge graph's external_plug owner watch_next first; ", ""),
    (PROCESS, "read cfg.knowledge_graph's watch_next (regime / tailwind / overhang / relative_strength / flags)",
     "build the company graph if there is none, then judge the run through its drivers and read its stored watch_next"),
    (PROCESS, "refresh watch_next as its own git commit if this run's findings materially diverge",
     "record a new watch_next if this run's findings changed it"),
    (PROCESS, "knowledge-graph file (watch_next section only), own commit -- conditional",
     "watch_next store -- conditional"),
    (PROCESS, "DuckDuckGo via Safari (Pass 1 web, Pass 2 news vertical)", "WebSearch (Passes 1 and 2)"),
    ("stock_tracker/mcp_server.py", """Does NOT drive the NSE Safari live-quote fallback or the Security-wise
    Archives backfill UI (Step 2b's manual paths -- use those directly if
    the archive fetch errors), news,""", "Does NOT cover news,"),
    ("stock_tracker/mcp_server.py", """Does NOT fall back to the NSE Safari live-quote page or drive the
    Security-wise Archives backfill UI -- those stay the skill's manual
    fallback/backfill paths, for when both urllib and curl fail; call them
    directly if this errors with""", """If both urllib and curl fail, report delivery % as unavailable. The same
    applies if this errors with"""),
    ("stock_tracker/utils/home.py",
     'value = os.environ.get("STOCK_TRACKER_HOME")\n    return Path(value).expanduser().resolve() if value else None',
     'value = os.environ.get("STOCK_TRACKER_HOME") or "~/.stock-tracker"\n    return Path(value).expanduser().resolve()'),
    ("wyckoff_analyzer/wyckoff_accumulation_analyzer.py",
     '_HOME = os.environ.get("STOCK_TRACKER_HOME")',
     '_HOME = os.environ.get("STOCK_TRACKER_HOME") or "~/.stock-tracker"'),
    ("stock_tracker/utils/run_walker.py", '".claude", "skills"', '"skills"'),
    ("stock_tracker/configs/example.json", "~/project-companion/data/", "~/.stock-tracker/data/"),
    (SIGNALS, "NSE archive/Safari method\n(Step 2b's primary + fallback sources both work — the peer just needs its\nown symbol substituted)",
     "NSE archive\n(Step 2b's source; substitute the peer's symbol)"),
    (SIGNALS, "When the config's `knowledge_graph` carries a capex/demand plug (e.g.\n`government_capex`, `private_capex_cycle`, `datacenter_power_demand`), or the\nstock is",
     "When the stock is"),
    (SIGNALS, "Read the owner graph's\n`watch_next` for the plug first (`merge_graphs.py --plug-status`); it dates\nthe last print. ", ""),
    (SIGNALS, "Step 3d/6b", "Step 6b"),
    (SIGNALS, "whereas the graph store calibrates", "whereas an automated series calibrates"),
    (SIGNALS, " If you need the real near-month on an expiry day, read it\nfrom the graph store's `*_near_month_*` metrics rather than from\n`update_fno`.", ""),
]

PATTERNS = [
    (r"\buv run (?:--quiet )?python3?\b", "python3 scripts/run.py"),
    (r"`mac stock <verb>\n--help` gives the arguments", "each tool's description gives its arguments"),
    (r"`mac stock` verbs \(run through Bash; ", "MCP tools ("),
    (r"`mac stock ([a-z_]+)(?:\(slug\))?[^`]*`", r"`\1`"),
    (r"`mac stock`[ \n]+verbs", "MCP tools"),
    (r"cd ~/workspace/(?:stock-tracker-mcp|claude_for_mac_local)", 'cd "<plugin>"'),
    (r"~/workspace/(?:stock-tracker-mcp|claude_for_mac_local)", "<plugin>"),
    (r"\.claude/skills/", "skills/"),
    (r"[;,]?[ \n]*(?:—[ \n]*)?there is no vault[ \n]+daily[ \n]+note( \(this block replaces it\))?", ""),
]
