---
name: fed-rate-hike-odds
description: Refresh ontology/fed-rate-hike-signal-domain.json -- the odds of a rate HIKE at the next FOMC meeting, read off hawkish signals vs dovish offsets (core PCE/CPI, jobs, Taylor-rule gap, Fed communication, the OIS path, mortgage/housing transmission). Use when asked "what are the odds of a Fed hike", "run the fed rate hike signal", "fed odds graph", or around an FOMC, a CPI/PCE print, or notable Fed speak.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-12-23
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

## Taylor rule: recompute from inputs, show both versions

Never carry the figure forward or adjust the prior run's range. Each run,
write one line in `net_read.nodes.taylor_rule_prescription` with the inputs,
each dated and sourced, then both results:

- Inputs: `pi` = core PCE y/y; `r*` = SEP longer-run median minus 2
  (`neutral_real_rate`); `gap` = output gap, with its source, or 0 marked as
  an assumption; EFFR.

- Plain: `r* + pi + 0.5(pi - 2) + 0.5*gap`, and its gap to EFFR. This is the
  size of the hike case.

- Inertial: `0.85*EFFR + 0.15*plain`, and its gap to EFFR. This is the pace.

Worked example: pi 3.4, r* 1.4, gap 0, EFFR 4.14 gives plain 5.50 (+136bp)
and inertial 4.34 (+20bp). If another r* or gap is also plausible, show the
range and say which input makes it.

## Required reads

Every run has its own `net_read.nodes` entry for each of these; if nothing new
printed, give the last value with its date, and if it was not found, say so:

- `us_wage_growth` (average hourly earnings, ECI) -- its own entry, not a
  mention under `us_jobs_data`.

- `us_core_services_ex_housing` -- name CPI or PCE.

- `us_term_premium` -- when the 10y moved, say how much was term premium and
  how much the expected path. Only the path part is a hike signal.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- venue odds (CME, Kalshi, Polymarket, each on its own line), EFFR, 2y/10y,
core PCE/CPI (name the measure), the Taylor-rule inputs, both prescriptions and
their gaps (see **Taylor rule** above).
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
- `fed_balance_sheet_runoff` — the balance sheet as the second lever, in
  either direction: runoff, full reinvestment, or reserve management
  purchases. State the current regime from the latest implementation note;
  bill purchases to keep reserves ample are not an easing signal.
- `neutral_real_rate` — SEP longer-run median minus 2; NY Fed HLW as a
  cross-check. Changes only with a new SEP or estimate.
- `fomc_voter_composition` — the Fed's FOMC page. Tag every quoted speaker as
  voter or non-voter **at the next meeting** (seats rotate each January) and
  lead with the voters.
- `us_tariff_rate`, `us_core_goods_prices` (owned by
  `us-inflation-domain.json`) — BLS core goods CPI, BEA core goods PCE, Fed
  pass-through estimates. Say how much of the inflation overshoot is tariffs,
  and whether officials say they look through it.
- `us_labor_supply_growth` (owned by `us-labor-domain.json`) — labour force
  growth and breakeven payrolls. Read a weak payrolls print against it before
  calling it dovish: with steady unemployment it may be few new workers.
- `bank_lending_standards` — the Fed's quarterly SLOOS, with weekly H.8 loan
  growth between surveys.
- `us_services_activity` (owned by `us-activity-domain.json`) — ISM services,
  including prices paid.

## Close-out specifics

`watch_next.meeting` records the last decision (date, size, vote) and the
next meeting date including whether it carries SEP dots. Put the next
meeting, and any CPI/PCE/NFP print named as the tie-breaker, on the
`market-watch` calendar. Resolve the prior run's base case explicitly —
"Sep 14 base case (hike) resolved correctly on 09-16" is what makes the
`flags` history worth keeping.
