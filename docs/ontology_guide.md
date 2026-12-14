# Ontology and graph tools

Moved verbatim from `CLAUDE.md` (task:667e773d) so it is read on demand, not loaded every session.

## Ontology

`.claude/skills/stock-tracker/stock-tracker-domain.json` is the **closed topology of
vocabulary for the stock-tracker skill** — every financial term the skill
and its analyzer reason in (Wyckoff schematic + events, price overlays,
volume / ownership evidence, fundamentals, sector / relative strength,
thesis / confidence), each defined *only* in terms of other defined terms,
plus the typed relations between them (`precedes`, `corroborates`,
`contradicts`, `calibrates`, `determines`, ...). It answers "what is this
concept, and what is it to the others" — the counterpart to
`docs/methodology/`, which is the procedure. It lives beside the skill it
serves rather than under `ontology/` (which is now only the standalone
macro / sector reference graphs below), because it is skill-specific
vocabulary, not a shared graph. Deliberately *not* a map of the plumbing
(MCP tools, DB tables, control flow) — that is `concept_store/concepts.json`'s
job, per module. If a new term can't be defined using the existing
vocabulary, that is a design signal, not just a wording gap. Tracked in
git; an update needs its own commit like any other change, and every
`evidence` pointer should stay resolvable to a real file + symbol.

**Every `ontology/*.json` standalone reference graph** (macro regimes --
`us-macro-domain.json`, `fed-rate-hike-signal-domain.json`,
`ecb-policy-domain.json`, `boj-policy-domain.json`; India-specific --
`fii-flows-domain.json`, `large-cap-bank-domain.json`,
`india-macro-domain.json` (includes the RBI functions graph), `nri-deposit-reserve-route-domain.json`,
`upi-mdr-policy-domain.json`; event/classifier graphs --
`equity-drawdown-classifier-domain.json`,
`india-market-open-signal-domain.json`,
`kospi-open-signal-domain.json`; theme graphs --
`ai-capex-cycle-domain.json`; plus `gold-price-domain.json`,
`india-gdp-controversy-domain.json`) is
indexed with its own summary in **`ontology/README.md`** -- read that
file rather than this one for what each graph covers, its terminal
node(s), living `watch_next` sections, and its `external_plug` links to
other graphs. That file is the maintained index; this file no longer
repeats it, to avoid the two drifting apart. `ontology/README.md` also
covers the cross-graph reuse convention, the node-authoring rules, and
`taxonomy.json` (the canonical relation/category vocabulary every graph
in `ontology/` and `stock_knowledge_graphs/` conforms to).

### Run skills for the living graphs

The ten graphs that get re-run on a cadence each have a user-invocable
skill: `/india-market-open-signal`, `/kospi-open-signal`, `/us-market-open-signal`,
`/fed-rate-hike-odds`, `/dxy-rise-odds-signals`, `/ai-capex-cycle-n-bubble`,
`/fii-dii-flow-outlook`, `/index-inflows`, `/india-risk-regime` and `/weekly-india-signal` (bodies in `skills/<name>/SKILL.md`, symlinked from
`.claude/skills/`, same convention as `/stock-tracker`). A skill holds only
its graph's specifics — which nodes carry a live print, where it comes from,
the traps peculiar to that data. The shared run protocol is `docs/graph_run_card.md` (the checklist a run reads), backed by `docs/graph_run_protocol.md`: recall and read the current `watch_next`
first, read an `external_plug`'s owner graph before spending a web search on
it, resolve quote conflicts by cross-spread rather than source count, write
`net_read` as node-keyed JSON, never re-serialize these hand-formatted files
with `json.dump(indent=2)`, and close out with validate / calendar / memory
(commit only if nodes/edges/meta changed). `watch_next` is not in the graph
JSON: it is append-only rows in `~/project-companion/data/watch_next.db`
(`stock_tracker/utils/watch_next_store.py`: `show` / `put` / `history --diff`
/ `backup` / `restore`; iCloud-backed on every write), and
`watch_next_status.py` / `merge_graphs.py --plug-status` read it from there.

`scripts/merge_graphs.py` (with `scripts/find_similar_terms.py`; both
moved here from the former `ontology/tools/`) replaces the old
`ontology/collection.json` static rollup (removed — it was terms-only,
no edges, and went stale the moment a source graph changed). Point it at
any set of `ontology/*.json`
and/or `stock_knowledge_graphs/*.json` files and it merges them on demand:
nodes deduped by `id` (a term in more than one file keeps every source's
wording under `variants`, same convention the old rollup used), edges
unioned and tagged by source file. `--validate` checks every edge resolves
to a real node id and every relation is defined, across all the given
files at once — and every input graph's conformance to
`ontology/taxonomy.json` (the canonical relation wordings, node
categories and edge signs every `ontology/` and `stock_knowledge_graphs/`
graph copies verbatim): relation wording and use, category membership,
one category per shared native id (the defining graph's — `ontology/`
first, then `accounting-fundamentals`, then a sector graph), and that
every `external_plug` cites a `*-domain.json` that natively defines it.
`--trace NODE_ID` prints every edge touching a node across
files — the way to read a cross-graph "plug" node (e.g.
`fundamental_accounting_value`, imported into a company graph's
`earnings_power` from `stock_knowledge_graphs/accounting-fundamentals-domain.json`) as
one combined picture instead of hand cross-referencing. `--path FROM TO`
finds the shortest directed edge-path between two nodes across files —
e.g. tracing `accrual_ratio` in the generic accounting graph all the way
to a specific company's stock-value terminal node. `--plug-status FILE`
takes a single (unmerged) graph file, finds its `external_plug` nodes, and
for each one prints its owner file's `watch_next.updated` date plus any
text in the owner's `watch_next` mentioning that node id — read this
*before* web-searching for a plugged node's current value (e.g.
`fed_funds_rate`, `us_treasury_yields`) when refreshing a living graph's
`watch_next`: the owner file that natively defines the node has often
already done that research, dated, in its own last run. `-o out.json`
writes the merged graph for feeding to an LLM as a single blob. Nothing is
written back to the source files; run it fresh whenever you need a
combined view rather than maintaining a generated file.

`scripts/graph_explore.py` is the analytical counterpart to
`merge_graphs.py` — it loads the same graph files into a
`networkx.DiGraph` (adds `networkx` as a dep) and answers the
"how does A reach B, with what net sign" questions, using the signed
edges (`sign`: `+` / `-` / `±`; a path's net sign is the product, any
`±` makes it ambiguous). `paths FROM TO` enumerates every signed simple
path (not just the shortest, unlike `merge_graphs --path`); `blast NODE
[--reverse] [--depth N]` gives the full up/downstream reachable set;
`neighbors NODE` is a sign-aware `--trace`; `loops [--through NODE]
[--max-len N]` enumerates reflexive cycles (bounded — `simple_cycles`
is exponential unbounded on the full merged graph). Default file set is
every graph under `ontology/` + `stock_knowledge_graphs/`; `--files`
narrows it (accepted before or after the sub-command). Read-only, like
`merge_graphs.py`.

**Every `stock_knowledge_graphs/*.json` file** (per-company value/prospect
graphs, the sector-signal graphs, and the generic
`accounting-fundamentals-domain.json` base graph they specialise or reuse
ids from) is indexed the same way in **`stock_knowledge_graphs/README.md`**
-- read that file rather than this one for what each graph covers, its
terminal node, living `watch_next` sections, the cross-graph reuse
convention, and the node-authoring rules. Same reasoning as
`ontology/README.md` above: that file is the maintained index, this file
no longer repeats it.

