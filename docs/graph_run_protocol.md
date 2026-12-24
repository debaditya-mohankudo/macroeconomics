# Graph run protocol

Shared procedure for the twelve *living* ontology graph skills that get re-run on a
cadence rather than read as standing reference:

| skill | graph(s) | cadence |
|---|---|---|
| `/india-market-open-signal` | `ontology/india-market-open-signal-domain.json` | each NSE market morning, pre-open |
| `/kospi-open-signal` | `ontology/kospi-open-signal-domain.json` | each KRX market morning, before 09:00 KST (05:30 IST) |
| `/us-market-open-signal` | `ontology/us-market-open-signal-domain.json` | each US premarket session |
| `/fed-rate-hike-odds` | `ontology/fed-rate-hike-signal-domain.json` | around FOMC, data prints, Fed speak |
| `/dxy-rise-odds-signals` | `ontology/dxy-rise-signal-domain.json` | around NFP/CPI, FOMC/ECB/BoJ, dollar-moving shocks |
| `/ai-capex-cycle-n-bubble` | `ontology/ai-capex-cycle-domain.json` + `ontology/ai-capex-bubble-domain.json` | weekly-ish, and on a hyperscaler/semis print |
| `/fii-dii-flow-outlook` | `ontology/fii-flows-domain.json` + `ontology/index-inflows-domain.json` | after ~18:00 IST, and monthly on AMFI/NSDL |
| `/index-inflows` | `ontology/index-inflows-domain.json` | monthly on AMFI (~10th), fortnightly on NSDL (~5th, ~21st) |
| `/india-risk-regime` | `ontology/risk-regime-tier-allocation-domain.json` (+ re-check `ontology/risk-cycle-phase-map-domain.json`) | weekly or on a sharp move; premiums daily; AMFI monthly |
| `/weekly-india-signal` | `ontology/weekly-india-signal-domain.json` | weekly, Sat or Sun after the Friday NSE close |
| `/gold-price-action` | `ontology/gold-price-action-domain.json` | daily on a settled GC=F bar; after CPI/FOMC, a round-number break or a COT release |
| `/silver-price-action` | `ontology/silver-price-action-domain.json` | after CPI/FOMC, a COT release or a Silver Institute report |

Each skill owns what is specific to its graph — which nodes carry a live
print, where that print comes from, what the regime question actually is.
Everything below is common to all twelve and is *not* repeated in the skills.

**A run reads `docs/graph_run_card.md`, not this file.** The card is the
runbook. This file is the reference behind it: open one section, only when the
card's trigger for it fires (`grep -n '^## ' ` this file, then read that range).

The invariant: **`nodes` and `edges` are the stable graph, in git;
`watch_next` is the only section a run rewrites, and it lives in SQLite, not
in the graph JSON.** `stock_tracker/utils/watch_next_store.py` keeps it in
`~/project-companion/data/watch_next.db` as append-only, dated rows (backed
up to iCloud `Databases/watch_next_backup.sqlite` on every write). A refresh
is a `put`; the graph file is untouched and a watch_next-only run needs no
commit. A missing DB, a graph with no row, or a DB older than the JSON is a
hard error, never an empty read. If a run cannot express what it found
using the existing nodes, that is a graph-design signal — add the node/edge
in its own commit and say so — not a reason to narrate it in `watch_next`
prose.

## 0. Is today's run already in the vault? (detail)

The command is in the card's step 0.

Rows are oldest first, so the last line is the newest. Keep `--limit 1000`: the
default 100 drops the newest rows. If nothing matches, raise `--days`, then use
the `vault-search` skill. Never `ls`, glob, `grep` or `mac vault list` the vault
itself: it is on iCloud and file walks hang. Then read the note (`mac vault read`)
and the stored `watch_next` row (`show <graph>.json --brief`).

- **Note exists and the row's `as_of` is still current** (same settled bars, no
  new session): the run is done. Report the note. Re-fetch only the items its
  `Next`/`flags` say were not yet posted (a print, a COT, a FRED day) and check
  whether they have posted. State "nothing new" if they have not; do not redo
  the sourcing.
- **Something posted that moves a node:** update the row, then append a dated
  `##` section to the note (never a second note, except the `_2` rule below).
  Fix any line the new data makes stale (a "not posted" that now is).
- **No note, or the `as_of` has expired:** run the card's full checklist.
- A mismatch between the note and the row (the note says "not posted", the row
  holds the value) means the note is stale: say so and prefer the row.
- **Row check, first:** row ids are one sequence shared by every graph, so a
  number alone means nothing. Match both: the note's `watch_next_row` must
  appear in `watch_next_store history <graph>.json` for THIS graph (a number
  missing from that list belongs to another graph's run: the note's row is
  wrong, say so), and only then compare it with that history's newest row. A loader
  (`load_cot`, `load_fed`, ...) can write a newer row after the note was saved,
  so a higher row number means the note is behind: diff the two, append a dated
  `##` section and fix the row number in the note's frontmatter and title.
  `mac vault` has no in-place edit: rewrite the note with `mac vault write`
  from a scratchpad copy and `diff` it against the original.

## 1. Pre-flight (before any web search)

1. **Recall first.** `mac memory search` on the graph
   name and its subject. These runs accumulate corrections (misattributed CDS
   prints, stale news dated to the wrong month, resolved quote conflicts);
   re-deriving them costs a wrong read, not just time. There is no vault
   search here: the prior `watch_next` row (step 2) is the starting point, so
   each row must carry its unresolved open tests and data gaps in `flags`,
   and the previous call scored against its close. The vault run logs
   (section 5.4) are write-only for the run; read one only if the prior row
   is missing or stale.
2. **Read the current `watch_next`** of the target graph:
   `uv run python -m stock_tracker.utils.watch_next_store show <graph>.json --brief`
   (current read, open tests and flags; per-day history is trimmed, and
   whatever was left out is listed under `_omitted`. Drop `--brief` for the
   full body. `history <graph>.json --diff` shows what the last run changed). The run is a
   *diff* against it: what moved, what resolved, what is still open. Carry
   forward an unresolved flag rather than silently dropping it.
3. **Plug owners before the open web.** For every `external_plug` node,
   read the owner graph's `watch_next` first — it is in the store, dated, and
   usually better-sourced than a fresh search:
   ```
   uv run python scripts/merge_graphs.py ontology/<graph>.json --plug-status
   uv run python scripts/watch_next_status.py --plugs-only
   ```
   `--plug-status` prints each plug's owner file and that owner's
   `watch_next.updated`; `--plugs-only` flags every graph whose plugged-in
   numbers are now behind their owner. Only search the web for nodes no
   fresher sibling covers.
4. **Ambient calendar.** `mac calendar list_events --calendar market-watch
   TODAY TODAY+7` (or `--calendar 333ADFD2-5621-4254-95EA-8D3EC63FFEE0`;
   `mac calendar get_events_by_date DATE` covers a single day). A print, holiday, expiry or policy decision
   on the calendar is the backdrop; check it before reading a move as
   idiosyncratic.

   The listing shows titles only; add `--full` for **notes**, and read them
   for the events that bear on the graph: they are written by
   prior runs and routinely carry figures, named tests and the graph node
   they key off — a dated internal source on the same footing as a plug
   owner's `watch_next`. Widen the window past 7 days when chasing a
   specific catalyst. The 2026-10-01 ai-capex run deferred this read to
   close-out and nearly shipped without the bearish half of the Micron
   print, which was sitting in an event note two days out and in none of
   that pass's search results.

5. **Browser, if a pull needs it.** Run `/safari-tab-check` first: `mac browser
   js` / `read` / `screenshot` act on the *front* tab, which is usually the
   user's, so open with `mac browser open --new-window <url>`, pass
   `--expect-host <host>` to every front-tab verb, and close only your own
   (`mac browser close_tab --expect-host <host>`).
   Try `curl` / `WebFetch` first. For FRED use the bare `fredgraph.csv?id=<ID>`
   (§4: no `&cosd=`, no browser UA).

## 2. Sourcing discipline

- **Primary over wire.** Prefer the venue or the statistical agency: FRED /
  home.treasury.gov for yields, NSE's own endpoints and the UDiFF bhavcopy
  for India F&O, AMFI's Excel for category flows, nseix.com for GIFT. A
  brokerage page restating a wire is not a source, and two wires repeating
  each other are not two sources.
- **Date every item against its primary report.** Search summaries mix
  months and years freely — the "OpenAI pulls back from Stargate" item that
  entered a 2026-09-11 run was the March 2026 story. If the event date
  can't be established, it does not go in.
- **Resolve a quote conflict by cross-spread, not by source count.** When
  two series for the same instrument disagree, compute what each implies
  for a correlated instrument (Brent–WTI, futures–cash basis, ADR–domestic
  parity). A reading that forces an abnormal cross-relationship is the
  stale one. Then pull the disputed session's daily OHLC bar, which settles
  it outright. (Brent on 2026-09-30: the two-source $103 lost to the
  one-source $97; the $13 Brent–WTI spread was the tell.)
- **Keep contested numbers, don't pick silently.** Where both feeds are
  defensible, store both in the metric store with
  `confidence='contested'` (`stock_tracker/utils/graph_metrics.py` keys on
  `source`) and say in `flags` that it is unreconciled.
- **Expected lag, not equality.** A pre-open read legitimately consumes the
  *prior* trading session's prints. Staleness is the lag being larger than
  one session, resolved through
  `stock_tracker/utils/trading_calendar.py` so a weekend or NSE holiday
  gap does not read as stale.

## 3. Writing `watch_next`

- `net_read` (or `current_reads`) is **node-keyed JSON, never a prose
  paragraph**: `{"nodes": {<node_id>: <short reading>}, "verdict": "..."}`,
  optionally with a small dated `events` array. Don't pile per-day history
  into the body (dated `regime` entries, an ever-growing `events` or
  `flags`): every earlier row is already kept and `history` reads it.
  Drop a resolved flag rather than carrying it. Every key must be a real
  node id — no placeholder keys for things no node backs (the old
  `adr_parity` and `nifty_fno` keys were removed for exactly this).
- Each read names its own `source`, and where a sibling node could be
  mistaken for independent confirmation, a `cross_read` line saying so.
  Two legs of one position (index futures + its option chain) are one
  reading seen twice, not two.
- `regime` is the one-paragraph synthesis — what the run *concluded* and
  what would falsify it. `flags` carries data-quality facts and open
  questions, keyed by node where possible.
- `updated` / `as_of` / `session` get the real date and, for same-day
  graphs, the pass time. A same-day signal graph's `as_of` **expires at the
  next session** — never carry it forward as a standing read. For a graph
  with a Market Signals tile, `as_of` starts with the data's `YYYY-MM-DD`
  (rule in `graph_run_card.md`).
- `vault` (optional, top-level): the vault note path this run's report
  goes to (section 5.4), e.g.
  `"Market/Flows & Regime/India Open Signal/India Open Signal_2026-11-06.md"`.
  Blank or absent when the run writes no vault report. It is a pointer, not
  a node key, so it sits beside `regime` / `flags`, never inside `nodes`.
  The path follows from the 5.4 table, so set it before the `put` and then
  write the note citing the row number the `put` returns. If the vault write
  fails, `put` again with `vault` blank rather than leave a dangling path.
- **Write it with `put`, not into the graph file:** save the new object as
  JSON (scratchpad) and run
  `uv run python -m stock_tracker.utils.watch_next_store put <graph>.json <file.json>`
  (`-` reads stdin). Rows are append-only, so the previous run stays as
  history. `put --patch` records a complete row from only what changed; use it
  only where the graph's skill says so (DXY and gold since 2026-12-24).
  The graph JSON no longer carries a `watch_next` key; never add one
  back. A brand-new graph needs a first `put` (use `{}` if it has none)
  before any reader will accept it. The graph files are still
  hand-formatted: never re-serialize them with `json.dump(..., indent=2)`
  when you edit nodes or edges.

## 4. Optional: metrics, evidence, inference

Only where a graph's skill says the store covers it:

- `stock_tracker/utils/graph_metrics.py` — date-keyed magnitudes per
  `(graph_file, node_id, metric, as_of, source)`, reached through `mac graph_metrics`
  (each verb runs the module with `--json` and returns one JSON object; the
  module command line stays for tests and debugging). Verbs: `load_flows`,
  `load_bhavcopy <csv>`, `load_ai_capex`, `load_us_macro`, `load_us_open`,
  `load_fed`, `load_kalshi`, `load_treasury_par`, `load_fii_flows`, `load_etf_premium`, `record`,
  `record_amfi_overseas`, `ingest_fred`, `series` (row cap is `--rows`), `latest`, `freshness`.
  A loader returns `rows` written, `failed` legs and, when FRED times out
  from Python, a `safari` object: open its `navigate` page with
  `mac browser open --new-window`, run its `js` with `mac browser js --expect-host stlouisfed.org '<js>'`,
  poll its `poll` expression, save the JSON, then `mac graph_metrics ingest_fred <file>`.
  **A FRED "timeout" is usually your own User-Agent.** `fredgraph.csv` stalls any request
  sent with a browser UA (`Mozilla/5.0`) and answers curl's or urllib's default in ~0.2s
  (found 2026-11-06, fixed in `_fred_csv`; repeated 2026-11-18 with a hand-written
  `curl -A "Mozilla/5.0"`, which returned empty twice before a bare `curl -s -m 20` worked).
  Never add `-A "Mozilla/5.0"` to a FRED call; try the bare curl before opening Safari.
  **Never add `&cosd=` either** (2026-12-19): FRED answers 403 to a start date, and 200 in
  10-12s to the bare id; take the full CSV and filter it. Some series (DGS30, DFII10, DEXJPUS,
  DCOILWTICO, PCEPILFE that day) were 403 even bare. curl and the Python client gave the same
  answer on all ten series, so a 403 is a blocked series: switching client will not help. The
  reads in the JSON cite these; the series is a query, not a sibling JSON key.
  **Run `freshness` first** (`mac graph_metrics freshness [--graph-file F] [--stale-only] [--node SUBSTR]`):
  newest `as_of` against the last NSE session (`expected`), so a Safari/FRED
  fallback or a web search only chases what is genuinely missing. With `--graph-file` it
  lists metric names grouped by node and `as_of` (older than `expected` = stale); add
  `--node` for `source`, `confidence` and `n_rows`. With neither it gives one line per graph.
  Each row carries a `cadence` (daily, weekly, monthly, quarterly, event) and `cadence_source`
  (declared, inferred, none); `stale` means overdue for that cadence (weekly 10, monthly 45,
  quarterly 135 days after the period the date covers, longer for the series in `LAG_RULES`; event
  never), so `--stale-only` lists only what is due. A row with cadence `none` is undeclared and
  keeps the daily rule: declare it with `mac graph_metrics set_cadence <node> <metric> <c>` or a rule
  in `CADENCE_RULES`. `freshness --cadence-report` lists declared cadences the stored dates disagree with.
  Expired futures contracts are left out of the list and the counts; `--full` (or `series`)
  still returns them.
  **Query the store before searching** for any number it covers: the loaders
  are incremental (each metric resumes from its newest `as_of`, so a 0-row
  run means nothing was missing) and report a failed leg instead of dropping
  it. India graphs: `load_flows` / `load_bhavcopy`;
  fii-flows: `load_fii_flows`. AI-capex graphs: `load_ai_capex` (closes +
  volume via yfinance). US graphs: `load_us_open`, `load_fed`, `load_kalshi`
  (FOMC odds), `load_treasury_par` (par curve onto the us-macro yields plug).
  Risk regime: `load_etf_premium`, `record_amfi_overseas`.
  **Shared plug nodes are stored once, under their owner graph**
  (`load_us_macro`, graph file `ontology/us-macro-domain.json`: funds rate,
  2/10/30y, the 10y real yield, the ACM term premium, HY/IG OAS
  (`corporate_credit_spreads`), dollar, Brent, gold;
  FRED with a source-tagged yfinance fallback
  for 10y/30y only) -- every other graph's skill queries that copy with
  `mac graph_metrics get <node>` instead of
  keeping its own. A node two graphs both define natively still has one
  owner and one copy: `us_real_interest_rate` lives under us-macro beside
  the `us_term_premium` it decomposes, not under fed-hike, which also
  defines it. When a `series` call comes back with no `points`, its
  `stored_elsewhere` names the `graph_file` that does hold that node -- read
  it before concluding the figure needs sourcing. FRED lags a session and often times out; the 10y/30y then
  arrive from `yfinance:^TNX/^TYX` (source-tagged, `secondary`, can differ a
  few bp from H.15 -- say which source a quoted yield came from). The funds
  rate, 2y and the rest have **no fallback**: a FRED outage leaves them
  empty, so search them and `record` the figure. `record` routes a plug node
  there by default and refuses a node it cannot place without `--graph-file`
  (required for any node that is not a shared plug or an ai-capex node). A
  figure with no feed (hike odds, CDS, capex guides) is searched once, then
  saved with `record <node> <metric> <date> <value> <unit> <source>
  [--graph-file <graph>]` so the next run
  reads it; no row for a node means carry-forward, not refresh. Feeds that
  disagree are both stored, `confidence='contested'`.
- `scripts/factor_graph.py infer --evidence-file <graph>-net-read-evidence.json`
  — loopy BP over the signed edges for a probability on the terminal node.
  The `*-net-read-evidence.json` files are **hand-judged 0/1 snapshots that
  go stale the moment `watch_next` is overwritten**; if a run uses one,
  regenerate it in the same pass and date it to the same session, or skip
  the inference. Do not propose replacing these files with a pure derive —
  the store covers a fraction of the nodes the hand file sets; the decided
  shape is a merge tagging each node `derived | hand | absent`.
- `stock_tracker/utils/factor_snapshots.py` — records a dated BP run so
  beliefs can later be scored against forward returns.

## 5. Close out

1. **Validate.** `uv run python scripts/merge_graphs.py --validate <files>`
   — every edge resolves, every relation is defined, taxonomy conformance.
   If nodes/edges changed, also `scripts/graph_explore.py neighbors <node>`:
   its header's loaded-edge count must match the file's, since
   `networkx.DiGraph` silently drops a parallel edge that validation passes.
2. **Commit only if a tracked file changed.** A watch_next-only run has
   nothing to commit: the `put` is the record. If the run added or changed
   nodes, edges or meta, or regenerated a `*-net-read-evidence.json`, commit
   those files on their own, message
   `task:<id> <graph>: <date> <the change>`, staging explicit paths. The
   commit gate (`mac git commit` and the PreToolUse hook) refuses any commit
   without a `task:<id>`, so cite one. For a trivial commit (an evidence-file
   refresh, a doc tweak) reuse the last committed task's id; open a new
   task via `tasks__create` (which also activates it) only when the change
   is substantial enough to need its own tracking. Record the sha with `tasks__add_commit`. A
   watch_next-only run still needs no task, because it commits nothing.
3. **Dated catalysts to the calendar.** Any date the run says to check on a
   specific day (FOMC, NFP/CPI print, expiry, AMFI release, earnings,
   IPO pricing) goes to `market-watch` via
   `mac calendar add_event --calendar market-watch --notes "..." TITLE START`,
   replacing an existing event (`mac calendar delete_event`, then
   `add_event`) rather than leaving a stale one. `watch_next` text only surfaces if someone
   re-reads the file.
4. **Write the run to the vault, not memory.** A run log is point-in-time
   (the read, what moved it, scored tests, data-source quirks), so it goes to
   the vault, not `MEMORY.sqlite`. Write it with `mac vault write <path> "$(cat <file>)"`
   (a later same-day pass: `mac vault append`, where the graph's row says passes
   append); the path comes from `docs/graph_vault_notes.md`. Archive notes
   (`run logs archive.md`) are no longer appended to. The graph → vault-note
   table lives only in `docs/graph_vault_notes.md`, so
   there is one copy to keep current.

   The same path goes in the row's `vault` key (section 3), so the row
   points at the note and the note cites the row.

   Give each entry the `watch_next` row number, the read, what moved it and
   a `How to apply:` line for the next run. Save a **memory** only for a
   durable methodology lesson or correction that outlives the run (a source
   that is wrong, a sizing rule, a trap), never the daily read itself.
