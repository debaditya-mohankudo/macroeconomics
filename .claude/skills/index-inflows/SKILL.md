---
name: index-inflows
description: Refresh ontology/index-inflows-domain.json -- where money entering Indian equity lands (large/mid/small cap tier and sector), from AMFI's monthly category flows, NSDL's fortnightly sector-wise FPI file and the investor_matrix. Use when asked "run the index inflows", "where is the money going", "which tier/sector is taking inflow", "AMFI flows", "NSDL sector FPI", or when the AMFI monthly report (~10th) or an NSDL fortnightly file (~5th and ~20th) lands.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(mac schedule *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-11-03
---

# Index inflows

**Check the dashboard before running:**
<https://claude.ai/artifact/WdrMevcvnpMSAaRC5rNpJe> (monthly flows, Aug-Nov
2026). If no AMFI month or NSDL fortnight newer than the prior row's `as_of`
is out, point the user to it and stop: no run. After a run that adds a full
month, add that month to the dashboard's data file.

One graph, `ontology/index-inflows-domain.json`: capital sources (SIP, lump
sum and NFO, retail direct, passive, EPFO, foreign) routed through channels
(SEBI category, benchmark mapping, flexi-cap discretion, FPI sector tilt)
into `cap_tier_inflow_leadership` and `sector_inflow_leadership`. Its
`watch_next` holds the tier/sector reads (`net_read`), the NSDL sector tables
(`fpi_sector_*`), the `investor_matrix`, `gaps` and `sources`.

This skill is the **slow, release-driven** half. The daily half (exchange
cash capture, participant OI, `fii-flows-domain.json`) is
`/fii-dii-flow-outlook`; run that first when the FII/DII rows of the matrix
are stale, and do not repeat its capture here.

Read `docs/graph_run_card.md` first (pre-flight, sourcing, `watch_next`
authoring, close-out). This file is only what is specific to this graph.

## Pre-flight (already run)

The output below covers the card's §0, §0.5 (the question) and §1 steps 1-3
and 5, plus freshness. Don't rerun those commands unless a step says FAILED
or `_omitted` names something you need. Still yours: scoring the prior
falsifier (§0.5), the live plug owners' reads (a DEAD owner is not a source),
the loaders and `series`, calendar `--full` notes, and deleting any reminder
marked DELETE. Memory hits are names only (`mac memory get <name>`) and
freshness lists only stale rows.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh index-inflows "FII-DII Report_" 'inflow|amfi|nsdl' --schedule=index-inflows`

## 0. What is due

Releases drive this run; a run with no new release only refreshes the
matrix's exchange-cash rows.

| Release | Cadence | Source |
|---|---|---|
| AMFI monthly report (category flows, SIP, ETFs, index funds) | ~10th of the next month | `portal.amfiindia.com/spages/am<mon><yyyy>repo.xls` (e.g. `amaug2026repo.xls`), read the Excel directly |
| AMFI monthly note PDF (overseas FoF/ETF net flow + AUM) | same day | the PDF only; nothing scrapes it |
| NSDL fortnightly sector-wise FPI | ~5-6 days after the fortnight ends (Oct 1-15 was out by 10-21) | `fpi.nsdl.co.in/web/StaticReports/Fortnightly_Sector_wise_FII_Investment_Data/FIIInvestSector_<Mon><DD><YYYY>.html`; curl cannot reach the host, read it in Safari |
| Exchange cash FII/DII, participant OI | daily | `fii_dii.db` via `/fii-dii-flow-outlook` |

Check `market-watch` for the AMFI and NSDL events (their notes carry the
baseline and the named tests) and the open `market-watch-reminders` before
searching.

## 1. Numbers: store first

```
mac graph_metrics freshness --graph-file ontology/index-inflows-domain.json
uv run python -m stock_tracker.utils.fii_dii monthly      # sessions count = completeness
```

- Exchange-cash FII/DII monthly totals come from `fii_dii monthly`; a low
  `sessions` count means a partial month, not a small month.
- AMFI overseas FoF/ETF figures belong to the risk-regime graph's
  `indian_overseas_fund_demand`: after reading the note PDF, run
  `mac graph_metrics record_amfi_overseas YYYY-MM <fof_flow> <fof_aum> <etf_flow> <etf_aum> "AMFI Monthly Note <Mon YYYY> pNN"`. If a prior month was missed, enter it too.
- Everything else here (AMFI categories, NSDL sectors) has no loader: it is
  read from the primary file and written into `watch_next`.

## 2. Reading the releases

**AMFI monthly xls.**
- Rows to take: small, mid, large, large-and-mid, flexi, multi, thematic,
  sectoral, equity ETFs, equity index funds, gold and silver ETFs, debt
  index/ETF, overseas FoF and overseas ETFs, equity total (net, gross
  mobilised, redemptions), and the SIP column.
- Compare against the month before in `net_read.nodes` and keep both
  months in the text.
- The SIP column sums to a figure that differs from the press record
  (Sep: 30,838 vs 32,297). Say so; do not reconcile.
- SIP-by-category is not in the monthly xls, so `sip_scheme_mix` and the
  SIP/lump-sum split carry the last month that had it, labelled with its
  date.

**NSDL fortnightly.**
- Take the *Equity-INR* column of the *Net Investment* block for the new
  fortnight. The previous fortnight's column in the same file must
  reproduce the stored figures exactly: that is the integrity check.
- Store as `fpi_sector_<mon>_<yyyy>` with `totals`, a per-fortnight sector
  dict and a `cross_check` against exchange cash over the same sessions
  (`fii_dii.db`).
- Fold sectors into graph nodes with `sector_mapping` (consumption = FMCG +
  durables + consumer services; energy = oil-gas + power + utilities;
  infra_capex = capital goods + construction + construction materials).
  Telecom, services, chemicals and textiles are unmapped. PSU has no NSDL
  sector, so `psu_index_inflow` stays unmeasured.
- NSDL is the only direct sector flow series. It does not split by tier.

## 3. The traps (do not reconcile these away)

- **Three views disagree on purpose.** Exchange cash is secondary-market
  only. NSDL includes primary issues and blocks, so it can show net buying
  in a month cash shows selling (Aug: ~Rs 37,000 cr apart). When they agree
  within a few thousand crore (Oct 1-15: -47,955 vs -49,935), say the
  selling is secondary-market. Always name the view.
- **Active fund flow is not index inflow.** It lands on the benchmark's
  constituents. A flexi-cap inflow has no fixed tier. Counting only AMFI
  categories understates large caps, because foreign, EPFO and passive
  money go there (`meta.how_to_read.caveat`).
- **No source publishes inflow per index.** Tier and sector nodes are
  *inferred*; mark them so. Keep the standing `gaps` entries (no per-index
  split, SIP total unreconciled, domestic sector positioning is weight not
  flow) rather than dropping them.
- **The matrix is read across a row, not down a column.** Sources differ by
  row (exchange cash, AMFI, NSDL) and are not additive.
- **Rank the tiers against each other**, not against zero: the question is
  where the marginal rupee went (small + mid vs large), and whether the
  foreign leg is selling the same sectors the domestic leg is buying.
- A DII print on an index-rejig date or a near-month expiry is discounted;
  sum FII + DII per day before claiming a streak.

## 4. Writing the run

- `net_read.nodes` keys must be real node ids. Update
  `cap_tier_inflow_leadership`, `sector_inflow_leadership`, the three
  `*_cap_index_inflow`/sector nodes that moved, `passive_index_flows`,
  `mf_sip_flows`/`mf_lumpsum_flows` (if the split is available),
  `nfo_supply` and the `investor_matrix` rows (FII, DII, MF, SIP, lump sum,
  passive, retail direct).
- `regime` states the conclusion and its falsifier. Carry an unresolved
  `would_confirm`/test forward; resolve a test that this release settles,
  explicitly.
- `pass` records what was and was not refreshed this time (e.g. "AMFI Sep
  unchanged, NSDL Oct 16-31 not yet out").
- Add the source to `sources` with the file name and the read date.
- Write with `watch_next_store put ontology/index-inflows-domain.json
  <file.json>`; never re-serialise the graph JSON.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- AMFI category flows (month, ₹ cr), NSDL fortnightly sector-wise FPI (file date, ₹ cr), and the investor_matrix totals. No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- which tier and sector take the inflow by node id, the edge sign and mechanism, the traps you did not reconcile away, and whether the reads agree with the edge signs. End with the verdict and the falsifier.

## 5. Close out (specifics; the generic steps are the card's)

1. Validate with the graphs it plugs from:
   `uv run python scripts/merge_graphs.py --validate ontology/index-inflows-domain.json ontology/fii-flows-domain.json ontology/sif-domain.json`.
2. Calendar: the next AMFI and NSDL events, with the new baseline and the
   named test in the notes.

## 6. Cadence and the schedule

The pre-flight's Schedule step lists this skill's jobs (`index-inflows-amfi`,
`index-inflows-nsdl`) with their state; the dates live in `mac schedule`, not
here. AMFI is monthly (~10th); NSDL lands ~5th and ~21st. The exchange-cash
matrix rows refresh with `/fii-dii-flow-outlook` after any NSE session.

- No job runnable and none waiting: there is no new release. Stop unless the
  user asks for the cash rows only.
- A job on a `confirm` gate: ask the user whether the input is out; only
  after they say yes run `mac schedule confirm <key>`.
- `index-inflows-nsdl` is browser-dependent: never start it unprompted.
- Close-out, after the vault note is written and only if a release newer than
  the prior `as_of` was scored: `mac schedule done --result "<one line: what
  was refreshed or found>" <key>`. A run that stopped early, or found no newer
  release, never calls `done`, so the job stays due or waiting.
