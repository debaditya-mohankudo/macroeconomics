# Graph run card

A run tests the last call, then answers the graph's question again. Score the
prior row's falsifier first (§0.5); everything after that is sourcing for the
new answer.

The runbook for a living-graph run. Reference: `graph_run_protocol.md` (§N);
open a section only when its trigger below fires, never the whole file.

`nodes`/`edges` are in git. A run rewrites only `watch_next`
(`~/project-companion/data/watch_next.db`), never a key in the graph JSON.

Your vault path and layout (`<name>` = e.g. `index-inflows`, `risk-regime`, `ai-capex`, `fed-rate-hike`):
`awk -F'|' '$2 ~ /<name>/' docs/graph_vault_notes.md`

## 0. Already run today? (first)

```bash
mac vault_log scan
mac vault_log recent --days 7 --kind created --limit 1000 | tr '}' '\n' | /usr/bin/grep '<folder/name from your row>' | tail -4
```

Keep `--limit 1000`; never walk the vault (`ls`, glob, `grep`, `mac vault list`): iCloud hangs.
**A note exists for today or this session → read §0 before doing anything else.**
No note → continue. No match at all and you expected one → §0.

## 0.5 The question (before any sourcing)

The injected pre-flight prints it under **Question**; by hand:
`jq '.meta | {goal, frame, terminal, how_to_read}' ontology/<graph>.json`.

1. Name the terminal node and the question it answers, in one line.
2. Read `meta.how_to_read` (weekly-india: `meta.checks`). It is the graph's own
   reading convention; the skill text does not repeat it.
3. Score the prior row's falsifier (`regime`, `would_*`) against the newest
   settled data: **held**, **hit** or **untestable yet** (and why). Put the result
   in `flags.prior_call_scored`. A hit falsifier is the run's headline.

## 1. Pre-flight (before any web search)

Skills that inject `scripts/graph_preflight.sh` have already run steps 1-3
and 5 and printed them; do only what the skill's pre-flight paragraph leaves
to you. By hand:

1. `mac memory search "<subject>"`; read only hits whose slug is about this graph.
2. `uv run python -m stock_tracker.utils.watch_next_store show <graph>.json --brief`.
   Diff against it; carry unresolved flags (rerun without `--brief` only for something
   `_omitted` lists). A missing row is an error.
3. `uv run python scripts/merge_graphs.py ontology/<graph>.json --plug-status` and
   `uv run python scripts/watch_next_status.py --plugs-only`: read owners before the web.
   Give `merge_graphs.py` `--dead-after-days 21 --brief`: an owner no run has refreshed in 21 days is DEAD,
   not a source; fetch those nodes yourself.
4. `mac graph_metrics freshness --graph-file <graph>`, then the skill's
   loaders and `series`. Shared plugs are stored under `ontology/us-macro-domain.json`.
   **A loader returns `safari` or `failed`, a figure has no feed (`record`), or
   feeds disagree → §4.**
5. `mac calendar list_events --calendar market-watch TODAY TODAY+7`, rerun with
   `--full` for the days that bear on the graph and read the notes. Then
   `mac reminders list --list market-watch-reminders` (due ≤ today+30, and overdue).
   **Delete every reminder in that list whose `dueDate` is more than 48 hours past**
   (`mac reminders delete ID`), done or not; carry a still-open test into `flags`.
6. Browser: try `curl`/WebFetch first (no browser User-Agent on FRED); Safari only
   through `/safari-tab-check`.

## 2. Sourcing

Primary over wire. Date every item from its primary report, else drop it. Settle a
quote conflict by cross-spread, then the session's OHLC bar (§2 if still unsure).
Store both values of a contested pair. Pre-open uses the prior session's prints.

## 3. Write watch_next

- `net_read`/`current_reads` = `{"nodes": {<real node id>: <short read + source>}, "verdict": ...}`;
  no prose paragraph or placeholder keys. `regime` = conclusion + falsifier.
  `flags` = data gaps and open tests by node; drop resolved ones, no per-day history.
  Same for every `would_*` / `supports_*` list: one entry per open test, keyed by node,
  rewritten in place. Never prepend a dated run entry; older rows keep the history.
- A read a sibling node could seem to confirm gets a `cross_read` line.
- Real `updated`/`as_of`/`session`; a same-day `as_of` expires next session.
  Graph with a tile in `dashboards/market-signals/templates/tiles.json`: `as_of`
  starts with the data's `YYYY-MM-DD` (newest print behind the headline figure).
- `vault` = your note path, set before the `put`; blank it if the vault write fails.
- `uv run python -m stock_tracker.utils.watch_next_store put <graph>.json <scratch file|->`
- No node can express a finding → add the node/edge in its own commit (§3).

## 4. Close out

1. `uv run python scripts/merge_graphs.py --validate <files>`.
2. watch_next only → no commit. **A tracked file changed (nodes/edges/meta/evidence)
   → §5 before committing**; never `json.dump(indent=2)` a graph.
3. Dated catalysts: `mac calendar add_event --calendar market-watch --notes "..." TITLE START`
   (replace, don't duplicate). Timed to-dos:
   `mac reminders create --list market-watch-reminders --due-date YYYY-MM-DDTHH:MM:SS`.
4. Vault note at the path in your `graph_vault_notes.md` row: the `watch_next` row
   number, the read, what moved it, `How to apply:` (for the reader: what to do
   or not do with the read, not what the next run should check). Write the note
   body to a scratch file, then:

   ```bash
   mac vault write "<path from your row>" "$(cat <scratch file>)"    # first pass of the day
   mac vault append "<path from your row>" "$(cat <scratch file>)"   # a later pass, if your row says passes append
   ```

   No `--help` needed; nothing else writes run notes. Memory only for a durable lesson.
5. Running BP inference or factor snapshots → §4.
