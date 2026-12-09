---
name: india-risk-regime
description: Refresh ontology/risk-regime-tier-allocation-domain.json (where Indian large, mid and small caps and commodities sit between capitulation and euphoria, and which tier carries the most forward downside) plus its cross-asset crowding layer (price extension, overseas-ETF premiums to NAV, AMFI overseas-fund flows, exit liquidity), then re-check the placements in ontology/risk-cycle-phase-map-domain.json. Use when asked "run the India risk regime", "refresh the crowding verdict", "which tier is riskiest", "how are infra and power doing", "are the overseas ETF premiums compressing", or after an NSE close when tier or crowding placements may have moved.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-10-04
---

# India risk regime + crowding

One run over two graphs:

- `ontology/risk-regime-tier-allocation-domain.json`: the numbers. Tier
  price position, valuation stretch, VIX, flows, forced selling and
  exhaustion, the behavioral nodes, the sector-by-tier layer, the
  cross-asset crowding layer and the IT stock screen. `watch_next.net_read`
  has `nodes` plus `sector_verdict`, `crowding_verdict` and `verdict`.
- `ontology/risk-cycle-phase-map-domain.json`: the placements. It holds no
  numbers. Each `market_segment` `occupies` a `cycle_phase`, and its
  `maps_to` names the risk-regime nodes behind the placement. Move a
  segment only when those nodes moved. Most runs change nothing here.

Read `docs/graph_run_card.md` first. It covers pre-flight, sourcing,
`watch_next` authoring and close-out. This file covers only what is
specific to these two graphs.

## Pre-flight (already run)

The output below covers the card's §0, §0.5 (the question) and §1 steps 1-3
and 5, plus freshness. Don't rerun those commands unless a step says FAILED
or `_omitted` names something you need. Still yours: scoring the prior
falsifier (§0.5), the live plug owners' reads (a DEAD owner is not a source),
the loaders and `series`, calendar `--full` notes, and deleting any reminder
marked DELETE. Memory hits are names only (`mac memory get <name>`) and
freshness lists only stale rows.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh risk-regime-tier-allocation,risk-cycle-phase-map "Risk Regime Report_" 'risk-regime|crowding|phase-map' --plug-heads`

## 1. Load the numbers (store first, fetch only the gap)

```
mac graph_metrics load_etf_premium      # overseas-ETF close / AMFI NAV - 1, six ETFs, incremental
mac graph_metrics load_us_macro         # yields, dollar, Brent, gold: the discount-rate and commodity plugs
mac graph_metrics load_fii_flows        # FII/DII cash + India VIX (run /fii-dii-flow-outlook's capture first)
uv run python scripts/crowding_scan.py          # price extension, 5y own-history percentiles
```

- `crowding_scan.py` covers the tier price legs (`nifty50`, `midcap150`,
  `smallcap250`: off-high, vs 200dma, 6m), the US and AI legs, China,
  metals and Brent. It is read-only. Copy what moved into `net_read.nodes`
  and `euphoria_capitulation_map`.
- Premium history: `mac graph_metrics get international_etf_premium_to_nav --limit 80`. Read the
  path, never just two points (see section 2).
- AMFI overseas FoF and ETF flows come only from the monthly note PDF
  (around the 10th). Read the figures off it, then
  `mac graph_metrics record_amfi_overseas YYYY-MM <fof_flow> <fof_aum> <etf_flow> <etf_aum>
  "AMFI Monthly Note <Mon YYYY> pNN"`. Nothing scrapes this, so a missed
  month stays empty.
- No feed: tier P/E (aggregators, often undated; state the date or say
  undated), SME listing gains, LRS remittances, fund-house subscription
  suspensions. Search once, then `record ... --graph-file
  ontology/risk-regime-tier-allocation-domain.json`.
- FII flows, the Fed path and AI capex belong to their owner graphs. Read
  their `watch_next` (`scripts/merge_graphs.py --plug-status`) before
  searching.

## 2. Reading the crowding layer

- **Crowding needs three legs** (`meta.how_to_read.exit_rule`): price
  extension at or above the 90th percentile of the asset's own history,
  Indian participation (fund caps, ETF premiums, flow parity) and social
  proof. One leg alone is not crowding.
- **Compression means falling below the post-spike trough, not the peak.**
  A peak-to-latest comparison reads a spike's unwind as deflation while the
  daily series may show premiums rebuilding off the trough.
  `premium_compression_signal` fires only when that base breaks; re-derive
  each ETF's base level every run.
- **The ETF's NAV lags the price by a session.** The NAV on date d reflects
  the prior US close, so a single day's premium carries about a 1pt timing
  error. Use the trend and the extremes, not one day.
- **Vehicle before underlying.** The Indian ETF premium can break before
  the underlying tops (silver, Jan 2026), so the vehicle fails first. `trim_into_liquidity_signal` should be read as
  "exit at NAV through the fund, not by an exchange sale at a premium"
  whenever premiums are wide.
- A washed-out underlying can still carry a crowded vehicle (China tech
  vs the Hang Seng TECH ETF's premium). Report both.

## 3. Reading the Indian tiers

- The ranking question is **forward downside per tier**, not timing.
  "Washed out" (price and valuation) is not "capitulated". Capitulation
  needs `forced_selling_pressure` to fade and `selling_exhaustion` to
  confirm: consecutive FII-positive sessions, the index-futures short
  covering, and VIX spiking rather than bleeding.
- The **DII cushion** test: DII buying while price still falls means the
  dip-buying reflex is failing. Count the sessions.
- The Nifty 50 is a financials (~36%) and energy bet. Read leadership in
  the sector-by-tier layer (`tier_sector_weights`, which is dated; refresh
  it when a rebalance lands) before reading index weakness as broad.
- **Infra and power** (`sector_infra_leadership`, `sector_power_leadership`):
  read each run from two index pages plus a stock basket.
  - NSE: on any nseindia.in page, `fetch('/api/allIndices')`. Store the
    result in `window`, then read it on the next js call, because an async
    return comes back empty. It gives Nifty Infrastructure, Energy, PSE
    and CPSE: last, 52w high/low, 1y %, P/E.
  - BSE: BSE Power, Utilities and Capital Goods come from
    `bseindia.com/sensex/IndexHighlight?type=2` via
    `mac browser read --expect-host bseindia.com text` (opened with
    `mac browser open --new-window`); js `innerText` returns empty. That page
    gives levels and 52w high/low but no 1y return.
  - NSE has no power index, and Nifty or BSE Energy is not a power gauge
    because Reliance and the oil names drive it.
  - Read power as three sub-groups, never one:
    - utilities: NTPC, Power Grid, Tata Power, NHPC
    - financiers: PFC, REC
    - equipment: BHEL, CG Power, ABB, Siemens (yfinance)
    Equipment trades as AI-power beta and sits mostly outside the Nifty 50.
- **Realty** (`sector_realty_leadership`, phase-map `indian_realty`): price
  off MOREALTY.NS (yfinance `^CNXREALTY` returns only a day). Read two
  sub-groups, never one: annuity (Phoenix, Oberoi, DLF) and residential
  launch (Godrej Properties, Lodha, Prestige). Before placing, read the
  `watch_next` in `stock_knowledge_graphs/indian-realty-sector-signal-domain.json`.
- **AI rotation test** (`ai_trade_rotation` plugged into infra/power,
  hypothesis: money leaving Korea/Taiwan AI buys Indian hard assets). Its
  current status is in `net_read.nodes.ai_trade_rotation`. Re-test on a full
  refresh with:
  - return since the AI peak (SOX/KOSPI, 2026-06-22) for INFRABEES and
    the power basket
  - daily correlation with KOSPI/TWII on the same day and the SOX lagged
    one session
  - the mean move on KOSPI <-2% days
  It confirms only on FII buying on Korea down-days, NSDL fortnightly FPI
  inflow into capital goods or power, and negative correlation over 20+
  sessions. The phase-map segments are `indian_infra`,
  `indian_power_utilities` and `indian_power_equipment` (led by
  `ai_hardware`).
- Behavioral nodes have no series. Mark them "inferred". Treat a bias as
  active only when two independent proxies agree.
- The `would_confirm_*` lists are the falsifiers. Tick or untick them
  explicitly in each run.

## 4. Phase map re-check

For each segment whose `maps_to` nodes moved, ask whether the tells now
classify it into a different phase. If yes, edit that `occupies` edge
(phase, confidence, direction) in its own commit and give the reason. If
not, leave the file untouched. The phase map is not refreshed for its
own sake.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- tier price extension vs 200DMA, overseas-ETF premiums to NAV, AMFI overseas-fund flows, and tier/commodity relative returns (each dated). No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- each tier's placement between capitulation and euphoria by node id, the crowding layer, the edge sign and mechanism, which tier carries the most forward downside, and any phase-map placement that moved. End with the verdict and the falsifier.

## 5. Cadence

- Premiums: daily is cheap (`load-etf-premium` after the NSE close). The
  verdict only needs rewriting when the premium path, the tier ranking or a
  falsifier changes.
- Full refresh: weekly, or when the market moves sharply (Nifty 52-week
  low or high, a VIX spike, an RBI MPC decision, a US CPI print or FOMC
  meeting).
- AMFI: monthly, about the 10th. Add the next month's calendar event when
  you enter the figures.
