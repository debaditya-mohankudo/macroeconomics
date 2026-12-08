# Skills review — 2026-10-04

Scope: the eight project skills under `skills/` (symlinked from
`.claude/skills/`) plus `docs/graph_run_protocol.md`. Every file, script and
`graph_metrics` subcommand they reference was checked and exists; all
symlinks resolve. Fixes landed in commit `2d94472`.

## Findings

| # | Finding | Status |
|---|---|---|
| 1 | `stock-tracker` pinned `model: haiku`, though news, the 6b confidence score and the checkpoint are judgment steps and the skill expects the model to plan its own route through the vocabulary + config. | **Fixed** — pin removed (session model applies). |
| 2 | The "Numbers: query the store first" block (plug nodes stored under `us-macro-domain.json`, FRED lag → yfinance 10y/30y fallback, no fallback for funds rate / 2y, `record ... --graph-file` for no-feed figures, contested feeds) was near-verbatim in `fed-rate-hike-odds`, `fii-dii-flow-outlook` and `us-market-open-signal`. | **Fixed** — moved into protocol §4; each skill keeps only its loaders, its own gaps and its `--graph-file`. |
| 3 | Protocol §4's loader list omitted `load-etf-premium` and `record-amfi-overseas` (used by `india-risk-regime`). | **Fixed.** |
| 4 | `stock-tracker` listed "Known slugs: `thangamayl`, `happiest_minds`" — 42 configs exist. | **Fixed** — list dropped; "list `configs/*.json` and ask" kept. |
| 5 | `stock-tracker`'s "Pre-open runs on a real trading day" paragraph restated the `effective_trading_date()` paragraph above it. | **Fixed** — removed. |
| 6 | `india-market-open-signal` warns that the calendar's auto-generated Thursday Nifty expiry events are wrong (weeklies expire Tuesday); other skills reading the 7-day calendar still see them. | **Fixed** — 13 wrong Thursday events deleted, Tuesday expiries (holiday-shifted to Monday on 10-19, 11-09, 11-23) added through Dec 2026; skill note updated. Generator lives only in the orphaned `claude_for_mac_local/.claude/worktrees/optimistic-ishizaka/src/db.py:421` -- if it runs again it will re-seed Thursdays. `calendar__delete_event` gained a `days` window arg to reach events past ±30 days. |
| 7 | `gold-silver-correlation`: hard-coded "~69" real gold:silver ratio; no link to `ontology/gold-price-domain.json`; chart `gold_silver_analysis.png` was tracked in git and dirtied the tree every run. | **Fixed** — ratio must be looked up; Context section points at the gold graph's `watch_next`; chart gitignored and untracked. |
| 8 | Dated precedents accumulating in skill text ("2026-09-30 carried both…", "CME ~65-66% vs ~53% on 09-28", "standing read through Sep 2026"). | **Fixed** — dated figures and incident specifics moved to memory (`skill-precedents-fed-fii-2026-09`, `skill-precedents-india-open-risk-regime-ai-capex-2026-10`); skills keep the rule. Protocol examples kept as the lesson anchors. |
| 9 | Graph-design questions parked as skill prose: `india-market-open-signal`'s missing `risk_on_offsets` row (Fed path repriced lower while yields made new highs) and `fii-dii-flow-outlook`'s term-premium decomposition note. | **Fixed** — `us_term_premium` added natively to `us-macro-domain.json` (`raises` → `us_treasury_yields`, fed by `us_fiscal_deficit`), plugged into `india-market-open-signal` (+ `risk_on_offsets_caveat`) and `fii-flows`; skill prose now points at the node. Validated. |
| 10 | `stock-tracker` lacked the `updated:` frontmatter the others carry. | **Fixed** (with #1). |
| 11 | `ai-capex-cycle-n-bubble`'s description spends its length on full graph paths, crowding out trigger phrases (milder in the others). | **Fixed** — description states the question in plain terms; file paths left to the body. |

## What works well

- `india-market-open-signal`'s GIFT-vs-basis rule and `india-risk-regime`'s
  "compression means below the post-spike trough, not the peak" — precise,
  each tied to a real miss.
- `fii-dii-flow-outlook`'s "three series that disagree on purpose" and its
  refusal to blend them.
- Protocol §1.4 (read calendar event *notes*) and §2 (resolve quote
  conflicts by cross-spread, not source count).
