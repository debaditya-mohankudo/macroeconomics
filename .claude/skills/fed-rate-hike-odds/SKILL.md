---
name: fed-rate-hike-odds
description: Refresh ontology/fed-rate-hike-signal-domain.json -- the odds of a rate HIKE at the next FOMC meeting, read off hawkish signals vs dovish offsets (core PCE/CPI, jobs, Taylor-rule gap, Fed communication, the OIS path, mortgage/housing transmission). Use when asked "what are the odds of a Fed hike", "run the fed rate hike signal", "fed odds graph", or around an FOMC, a CPI/PCE print, or notable Fed speak.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-10-04
---

# Fed rate-hike odds

Refreshes the `watch_next` of `ontology/fed-rate-hike-signal-domain.json`.
Terminal node `fed_hike_probability` — the odds of a **hike** (not a cut) at
the next scheduled FOMC. It is `ontology/us-macro-domain.json` re-centred on
the decision itself, with the India/rupee branch dropped and a household
transmission block added.

Read `docs/graph_run_card.md` first — pre-flight, sourcing discipline,
`watch_next` authoring rules, close-out. This file is only what's specific
to this graph.

## Pre-flight (already run)

The output below covers the card's §0, §0.5 (the question) and §1 steps 1-3
and 5, plus freshness. Don't rerun those commands unless a step says FAILED
or `_omitted` names something you need. Still yours: scoring the prior
falsifier (§0.5), the live plug owners' reads (a DEAD owner is not a source),
the loaders and `series`, calendar `--full` notes, and deleting any reminder
marked DELETE. Memory hits are names only (`mac memory get <name>`) and
freshness lists only stale rows.
The close-out needs the `_omitted` `meeting` key: `show` it.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh fed-rate-hike-signal "Fed Rate Hike Odds run" 'fed|fomc|rate-hike'`

## Numbers: query the store first, fetch only the gap

Load and query `graph_metrics.db` before any search for a level -- the
shared rules (plug nodes, FRED fallback, `record` for no-feed figures) are in
`docs/graph_run_protocol.md` §4:

```
mac graph_metrics load_us_macro     # funds rate, 2/10/30y, real 10y, dollar, Brent, gold -- the shared plugs
mac graph_metrics load_fed          # breakevens, PMMS mortgage rate, GDPNow (FRED only)
mac graph_metrics load_kalshi       # Dec-FOMC odds, one row per outcome (--event for the next meeting)
mac graph_metrics load_treasury_par # par curve, a day ahead of FRED's DGS* copy
```

- `load-fed` stores this graph's own FRED series (`inflation_expectations`,
  `us_mortgage_rate`, `gdp_nowcast`). FRED is its only source, so an outage
  means searching them.
- `usd_jpy`, `boj_policy_rate` and `carry_trade_positioning` are owned by
  `boj-policy-domain.json`; read it merged with the Fed graph.
- `us_real_interest_rate` is owned by `us-rates-fiscal-domain.json` (with the
  yields, term premium, deficit and auction demand; read it merged with the Fed
  graph), but its series is stored under us-macro: it is the decomposition leg of `us_term_premium` (nominal = real +
  breakeven = expected path + term premium), so both legs are stored together
  under us-macro by `load-us-macro`. Query it, like the other plugs, with
  `get us_real_interest_rate`.
  `load-fed` used to load its own copy, which split the decomposition across
  two `graph_file`s and made the us-macro lookup return nothing.
- `load-kalshi` stores Kalshi's odds under `market_policy_path` as
  `<meeting>_<outcome>_prob_kalshi` (last trade, pct; bid/ask in `value_text`).
  A same-day re-run replaces that day's row. `load-treasury-par` stores
  `par_1m..par_30y` under us-macro `us_treasury_yields`.
- No feed: **hike odds** from CME and Polymarket (`market_policy_path`),
  Fed speak, CPI/PCE/jobs, the Taylor-rule prescription. `record` each venue
  as its own row (`--graph-file ontology/fed-rate-hike-signal-domain.json`,
  source = the venue), never one blended number.
- `record` a no-feed figure with `--graph-file ontology/fed-rate-hike-signal-domain.json`.

## Structure to read it through

`meta.how_to_read` splits drivers into **`hawkish_signals`** vs
**`dovish_offsets`** — write the run as a two-column read, not a single
directional sentence. Both columns are usually intact at once; the verdict
is which one moved.

The self-damping loop is the thing to check before calling a repricing
durable: `fed_hike_probability → market_policy_path → us_treasury_yields →
us_mortgage_rate → housing_activity → jobs / GDP → fed_dual_mandate`. Higher
odds tighten the real economy and so argue down the next round of odds.

**The guidance channel usually drives the repricing, not the data** —
`fed_communication` (governors, the Chair, minutes, the dots) has moved the
odds more often than a print. Search
for dated speaker remarks explicitly, and respect the blackout window —
inside it, no new communication is the expected state.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- venue odds (CME, Kalshi, Polymarket, each on its own line), EFFR, 2y/10y,
core PCE/CPI (name the measure), the Taylor-rule prescription and its gap.
No judgment here; the graph computes nothing, so these are only the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the hawkish and dovish columns by node id, the edge sign and
mechanism that link them, the self-damping loop check, and whether the reads
agree with the edge signs. End with the verdict and the falsifier.

## Where each live node comes from

- `fed_funds_rate` / EFFR, `us_treasury_yields` (2y/10y/30y), real rates and
  breakevens — **FRED** (`DFF`, `DGS2`/`DGS10`/`DGS30`, `DFII10`/`DFII30`,
  `T10YIE`/`T5YIE`) and `home.treasury.gov`'s daily par curve. Primary.
  tradingeconomics / wire levels are secondary — usable, but say so in
  `flags`, and prefer whatever `us-macro-domain.json`'s `watch_next` already
  sourced that day.
- `market_policy_path` — the OIS curve; its near-meeting slice **is** the
  hike odds. CME FedWatch plus the prediction venues (Kalshi, Polymarket).
  **Quote each venue separately with its own date** — cross-venue dispersion
  has run 10-20pp and collapsing
  them into one number destroys the signal. Never carry a stale venue figure
  forward as current.
- `us_inflation`, `us_shelter_inflation`, `inflation_expectations` (owned by
  `us-inflation-domain.json`, which also holds the shelter → inflation →
  expectations edges and the CPI / PCE / PPI / import-price component nodes;
  read it merged with the Fed graph) — BLS CPI,
  BEA PCE. **Name the measure.** A "core 3.0%" and a "core 2.4%" in the same
  file are usually different definitions or vintages, not a contradiction;
  reconcile before relying on either (this has sat open as a flag).
- `taylor_rule_prescription` — the quantitative benchmark, via `calibrates`.
  State the prescription *and* the gap to EFFR; a wide positive gap is the
  hawkish column's strongest row.
- `us_mortgage_rate` — Freddie Mac **PMMS** weekly release (primary);
  30y fixed ≈ 10y UST + MBS spread. Then `housing_activity` / `us_house_prices` (owned by
  `us-housing-domain.json`)
  → `us_shelter_inflation`, the slow feed that decides when core falls.
- `gdp_nowcast`, `us_consumer_spending` (owned by `us-activity-domain.json`,
  with `us_manufacturing_data`, retail sales and industrial production; read it
  merged with the Fed graph) — Atlanta Fed GDPNow, BEA.
- `us_jobs_data`, `us_wage_growth` (owned by `us-labor-domain.json`, which
  holds the jobs → wage edge and the payrolls / unemployment / participation /
  JOLTS / ECI / productivity nodes; read it merged with the Fed graph) — BLS /
  ADP.
- `fed_balance_sheet_runoff` — QT as the second lever; don't let it drop out
  of the read just because the rate decision dominates coverage.

## Close-out specifics

`watch_next.meeting` records the last decision (date, size, vote) and the
next meeting date including whether it carries SEP dots. Put the next
meeting, and any CPI/PCE/NFP print named as the tie-breaker, on the
`market-watch` calendar. Resolve the prior run's base case explicitly —
"Sep 14 base case (hike) resolved correctly on 09-16" is what makes the
`flags` history worth keeping.
