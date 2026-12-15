---
name: silver-price-action
description: Refresh ontology/silver-price-action-domain.json -- why silver is moving and what state its trend is in, read off its monetary leg (gold, real yields, dollar), industrial demand (solar, electronics, manufacturing), supply, inventories and market balance, positioning and ETP flows, and cross-asset links (gold/silver ratio, copper, equities). Use when asked "silver price action", "why is silver falling/rising", "run the silver graph", "silver demand and supply", "refresh the silver read", or after a CPI/FOMC print, a COT release or a Silver Institute report.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-12-05
---

# Silver price action

Refreshes the `watch_next` of `ontology/silver-price-action-domain.json`
(terminal `silver_downside_state`). Gold's own path belongs to
`/gold-price-action` (quote its row, don't re-derive); the statistical
gold/silver band is `/gold-silver-correlation`.

Read `docs/graph_run_card.md` first (pre-flight, sourcing, `watch_next`
rules, close-out). This file is only what is specific to this graph.

## Pre-flight (already run)

The output below covers the card's §0, §0.5 (the question) and §1 steps 1-3
and 5, plus freshness. Don't rerun those commands unless a step says FAILED
or `_omitted` names something you need. Still yours: scoring the prior
falsifier (§0.5), the live plug owners' reads (a DEAD owner is not a source),
the loaders and `series`, calendar `--full` notes, and deleting any reminder
marked DELETE. Memory hits are names only (`mac memory get <name>`) and
freshness lists only stale rows.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh silver-price-action SILVER_PRICE_ACTION 'silver|metals'`

## First question: which leg is driving

Settle `silver_driver_regime` on **settled daily bars** from yfinance (`SI=F`,
`GC=F`, `HG=F`, `^TNX`, `DX-Y.NYB`, `^GSPC`, `^SOX`, `BTC-USD`, `INR=X`).

| Tell on the move days | Regime |
|---|---|
| Tracks gold; real yield and dollar move the opposite way | monetary |
| Moves with copper against gold; PMI or solar news | industrial |
| Falls with equities/SOX/BTC while real yield also falls | liquidation |
| Lease rates, EFP or local premiums jump; stocks drain | squeeze (fragile) |

Mixed evidence is a valid answer: name the legs and which dominates. Compute
the move against beta to gold (30d and 90d) before calling any of it
silver-specific.

## Numbers

**Macro prints: look in the stores before fetching.** For every print (PPI, CPI,
PCE, jobs, retail sales, hike odds): (1) `mac graph_metrics get <node> [metric]`
(e.g. `us_inflation`, `us_jobs_data`, `fed_funds_rate`), then (2) the owner's
watch_next, `uv run python -m stock_tracker.utils.watch_next_store show
<owner>.json --brief | grep -i <print>` (`fed-rate-hike-signal-domain.json` for
US data prints, `us-macro-domain.json` for shared series). Another run often
read the print hours earlier and kept it only in its row, not the metric store
(Nov PPI, 12-15: in the fed row at 19:08 IST, absent from `us_inflation`).
Fetch only if both are empty, and say which store you checked. Quote a
store-sourced print as "via <owner> row", not as read from the primary.

- Trend: 50d/200d, Wilder RSI(14), drawdown from the 2026 high, from `SI=F`.
  State that it is futures, not spot.
- Cross-asset: gold/silver ratio (`GC=F`/`SI=F`) with its 1y and 5y percentile;
  30d and 90d correlation to gold, copper, S&P 500, SOX, dollar; realised vol
  against gold's.
- Real yield, breakeven, 10y: FRED `DFII10`, `T10YIE`, `DGS10` by bare
  `curl` (no browser User-Agent), or `mac graph_metrics load_us_macro`.
- Balance, supply and demand: Silver Institute World Silver Survey (April) and
  interim review (November). Annual and partly forecast: give the report date
  and whether the balance includes ETPs. Never treat a deficit as a weekly signal.
- Industrial: China NEA solar installs (monthly), PV silver loading and
  substitution news, China/US/euro PMIs.
- Inventories: CME silver warehouse report (registered, eligible), LBMA monthly
  vault data, SHFE/SGE stocks. Report the change, not just the level.
- COT: `SILVER - COMMODITY EXCHANGE INC.`, futures-only non-commercial net,
  from the CFTC file. `mac graph_metrics load_cot` is **gold only**.
- ETPs: holdings in ounces or tonnes (SLV from iShares), never the fund price.
- India: imports, duty, MCX price, silver ETF premium to NAV.
- Policy: confirm tariff / critical-mineral / export-licence status at the
  primary source each run.
- Store hand-read figures with `mac graph_metrics record --graph-file
  silver-price-action-domain.json NODE METRIC AS_OF VALUE UNIT SOURCE` so the
  next run has a series.

## Write the read

`net_read.nodes` must cover, at least: `silver_driver_regime`,
`silver_trend_position`, `industrial_silver_demand`, `market_balance`,
`visible_inventory_tightness`, `speculative_positioning`, `silver_etf_flows`,
`gold_silver_ratio`, `silver_downside_state`. An unread node is a `flags`
entry, not a guess. `regime` carries a falsifier; resolve the prior one.

Report to the user as short tables: price and trend, drivers (monetary vs
industrial), supply/demand, cross-asset, then verdict, falsifier and next
dated prints. Preserve capital: lead with downside,
and don't suggest adding on a dip.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- settled SI=F bar (date, close, 1d/1w change), gold/silver ratio, real yields, DXY, copper, CFTC COMEX positioning, ETP holdings, and the latest Silver Institute balance. No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- which leg is driving (monetary, industrial, supply/inventory, positioning, cross-asset) by node id, the edge sign and mechanism, whether the reads agree with the edge signs, and the trend state. End with the verdict and the falsifier.

## Close-out specifics

Vault note: your row in `docs/graph_vault_notes.md`. Put the next COT, CPI/FOMC
and Silver Institute dates on `market-watch` (reuse existing entries). A
watch_next-only run commits nothing.
