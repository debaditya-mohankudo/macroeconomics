---
name: ai-capex-cycle-n-bubble
description: Refresh the paired AI-capex cycle and bubble graphs -- will AI infrastructure spend keep expanding, plateau or draw down, and is it justified or a fragile base awaiting a trigger. Use when asked "run the AI capex graph", "is the AI capex a bubble", "ai capex cycle refresh", or on a hyperscaler/semis print or an AI financing event.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-10-04
---

# AI capex cycle & bubble

Two graphs, one run — they are a cycle read and its diagnostic companion,
and refreshing one without the other leaves a plug stale:

- `ontology/ai-capex-cycle-domain.json` — terminal
  `ai_capex_cycle_trajectory` (expand / plateau / draw down over 4-8
  quarters), with `ai_capex_bubble_risk` and `ai_capex_digestion_risk` as
  the two failure-mode reads. Six lenses: demand & revenue justification,
  spenders + funding cushions, financing, physical supply chain, power, unit
  economics. `watch_next`: regime / `supports_continued_expansion` /
  `would_flip_to_plateau_or_drawdown` / flags.
- `ontology/ai-capex-bubble-domain.json` — terminal `ai_bubble_verdict`, fed
  by `bubble_fragility`. It decomposes the parent's `ai_capex_bubble_risk`
  into testable ratios. `watch_next`: regime / net_read (nodes+events) /
  `would_confirm_bubble` / `would_refute` / flags.

Read `docs/graph_run_card.md` first — pre-flight, sourcing discipline,
`watch_next` authoring rules, close-out. This file is only what's specific
to these graphs.

## Pre-flight (already run)

The output below covers the card's §0, §0.5 (the question) and §1 steps 1-3
and 5, plus freshness. Don't rerun those commands unless a step says FAILED
or `_omitted` names something you need. Still yours: scoring the prior
falsifier (§0.5), the live plug owners' reads (a DEAD owner is not a source),
the loaders and `series`, calendar `--full` notes, and deleting any reminder
marked DELETE. Memory hits are names only (`mac memory get <name>`) and
freshness lists only stale rows.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh ai-capex-cycle,ai-capex-bubble "AI Capex Report_" 'ai-capex|capex|bubble' --plug-heads`

## Numbers: query the store first, fetch only the gap

Settled closes and yields live in `graph_metrics.db` (`node_metrics`, graph
file `ontology/ai-capex-cycle-domain.json`), not in `watch_next` prose. Before
any search for a price or yield:

```
mac graph_metrics load_ai_capex   # incremental, ~10s
mac graph_metrics load_us_macro   # the yields/dollar/crude plugs
mac graph_metrics get hbm_supply mu_close
mac graph_metrics get us_treasury_yields
```

`us_treasury_yields` is a plug (owner `us-rates-fiscal-domain.json`), stored once under
`ontology/us-macro-domain.json` (not under this graph) -- pass that
`--graph-file`, or `series` returns every graph's rows.

- Stored: MU/NVDA/AMD/AVGO/ORCL/CRWV/^SOX close + volume (yfinance) here;
  10y/30y/2y and HY/IG OAS come from `load-us-macro` (HY OAS is
  `get corporate_credit_spreads hy_oas`, not under `ai_infra_debt_issuance`). A "close above X on >1.5x volume" test is a query, so use
  the `*_volume` metric against the 20d average rather than a news item.
- `load-ai-capex` resumes each metric from its newest `as_of`; a 0-row run
  means nothing was missing. FRED lags a session and often times out -- the
  10y/30y then arrive from `yfinance:^TNX/^TYX` (source-tagged, `secondary`,
  can differ a few bp from H.15). Say which source a quoted yield came from,
  and prefer the `fred:` row once it lands.
- No feed exists for hike odds, CDS/spreads, capex guides or deal terms:
  search those, then store the figure with `record <node> <metric> <date>
  <value> <unit> <source> [--confidence contested]` so the next run reads it
  instead of re-deriving it. Named-issuer CDS is in this class -- a missing
  row means carry-forward, not refresh.
- Reads in `watch_next` should cite the stored figure, not restate a number
  from a headline. Two feeds disagreeing -> store both, `contested`.

## Name sweep: search these five every run, before judging triggers

General AI-capex searches miss single-name news (a run missed OpenAI's
revenue shortfall this way). Run a dedicated search for **each** name, all in
one turn, covering the time since the last `watch_next` row. Use `extended`
mode if `standard` returns nothing dated inside that window.

| Name | Search for |
|---|---|
| OpenAI | revenue run-rate against plan, cash burn, funding round and valuation, compute commitments cut or deferred, IPO timing |
| NVIDIA | guidance and orders, vendor financing and equity stakes in customers, receivables / inventory / supply commitments, export limits |
| Oracle | capex and FCF, debt raises, rating actions, CDS and bond spreads, RPO concentration on OpenAI |
| CoreWeave | loan and bond pricing, CDS, refinancing, backlog conversion, delivery delays, customer changes |
| Anthropic (ANT) | revenue run-rate and growth against plan, compute commitments and campus financings (Nscale pause, the $30B financing), loans and chip-backed debt (the ~$17B Nvidia chip loan: size, Nvidia backstop share, signed or lapsed), ANT lock-up tranches / index joins / results date (close vs the 100 and 83 lines, 1.5x volume), model-withholding or safety slowdowns, funding or valuation changes |

- Report one line per name, including "nothing new since <date>".
- Mark anonymous-source press figures as such; `record` them `--confidence contested`.
- Check each hit against the triggers: a commitment cut or deferral, a failed
  or shrunk funding round, a downgrade, or a failed refinancing.

## The structural distinction that must survive the run

**A fragile base with no trigger reads as a bubble, not a burst.**
`disorderly_repricing` requires a `bubble_trigger_event` (`collapses_to`),
with fragility as the `amplifies` term. So "fragility rose" and "a burst is
underway" are different claims — say which, and if no trigger fired, say
that too.

Likewise keep `ai_capex_bubble_risk` (mispriced justification) distinct from
`ai_capex_digestion_risk` (an air pocket, not a bust). Take the standing
read from `watch_next.regime`; a run that flips it between the two should
name which lens moved.

## What the numbers are, per lens

- **Justification** — `capex_revenue_coverage` (~$8-10 of capex per $1 of AI
  revenue is the bubble test), `ai_revenue_to_capex_ratio`,
  `commitment_to_revenue_ratio`, `lab_revenue_growth`. Signal nodes carry
  `proxy` / `bubble_if` attributes: **heuristic thresholds, not backtested**
  — quote them as such.
- **Funding price, not just mix** — the binding variable moved from the debt
  *share* of capex to its *cost*. `ai_infra_debt_issuance`,
  `external_funding_share_of_capex`, `true_ai_leverage`,
  `capex_to_operating_cash_flow`, plus HY/HPC spreads and named-issuer CDS
  (`ai_counterparty_cds` for Oracle / CoreWeave, `hyperscaler_cds_basket`;
  read the two against each other into `ai_credit_stress_breadth`: a
  counterparty-only widening is contained, a basket widening is systemic).
  **Attribute a CDS or spread print to the right issuer** — two issuers'
  prints have been crossed before.
- **Circularity** — `circular_ai_financing`, `round_trip_revenue_share`,
  `top_counterparty_backlog_share`, `vendor_financing`,
  `counterparty_creditworthiness`.
- **Asset economics** — `gpu_useful_life_assumption` vs
  `depreciation_life_gap`, `roic_minus_cost_of_capital`,
  `datacenter_utilization_rate`, `gpu_rental_price`.
- **Valuation** — `shiller_cape`, `excess_cape_yield`,
  `ai_equity_multiple_premium`, calibrated by `dotcom_1999_benchmark`.
- **Open-weight disruption** — `open_source_model_parity` →
  `open_weight_price_gap` → `us_lab_pricing_power` / `us_lab_price_war` →
  `lab_revenue_growth`, offset by `jevons_demand_response` and
  `enterprise_onprem_ai_capex`; plus `china_compute_decoupling`,
  `chinese_model_usage_restrictions`, `frontier_guardrail_restrictions`,
  `ai_agent_safety_incident`, `frontier_agent_regulation_risk`.
- **Power** — the binding physical constraint since mid-2026:
  `datacenter_power_demand`, `grid_interconnection_queue`,
  `electrical_equipment_lead_times`, and the plugs
  `ai_power_supply_adequacy` / `time_to_power_gap` from
  `ontology/ai-energy-supply-domain.json` — read that owner graph rather
  than re-researching the power lens.
- **Consumer vs enterprise** — `ai_end_user_revenue` splits into
  `consumer_ai_revenue` / `enterprise_ai_revenue`, with
  `consumer_ai_promotional_discounting` lowering the former. All four major
  consumer providers discounting rather than holding headline price is a
  bubble-consistent signal on the justification leg.

## Cross-graph housekeeping (this is where staleness hides)

- `fed_funds_rate` plugs from `ontology/us-macro-domain.json` and
  `us_treasury_yields` from `ontology/us-rates-fiscal-domain.json`; `ai_borrowing` is a **shared id** with
  that graph (both files' edges union onto it) — don't redefine it.
  `ai-capex-bubble` additionally imports 34 ids from the cycle graph, 11
  company-level ids from
  `stock_knowledge_graphs/accounting-fundamentals-domain.json`, and
  `us_consumer_spending` from `ontology/us-activity-domain.json`.
- `stock_knowledge_graphs/oracle-growth-prospects-domain.json` consumes
  `ai_capex_cycle_trajectory` / `ai_capex_bubble_risk` /
  `circular_ai_financing`. After this run, `watch_next_status.py --plugs-only`
  will flag it as behind — refresh it or note the debt.
- Both graphs are compact one-object-per-line JSON. Splice; never
  `json.dump(indent=2)`.

## Validate

```
uv run python scripts/merge_graphs.py --validate \
  ontology/ai-capex-cycle-domain.json ontology/ai-capex-bubble-domain.json \
  ontology/us-macro-domain.json ontology/ai-energy-supply-domain.json \
  stock_knowledge_graphs/accounting-fundamentals-domain.json
```

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- hyperscaler capex guides and actuals (name the quarter), semis/AI-chip revenue and backlog prints, financing (debt issuance, vendor financing, off-balance-sheet), power/DC constraints, and the AI-name price and valuation reads. No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the cycle lens (expand / plateau / draw down) and the bubble lens (justified vs fragile base) by node id, the edge sign and mechanism linking spend to revenue to financing, whether the structural distinction survives, and whether the reads agree with the edge signs. End with the verdict and the falsifier.

## Close out: the vault note is a dated report, never an append

Save each run as a new note, `Market/Themes/AI Capex Report_<YYYY-MM-DD>.md`
(`mac vault write`; a same-day second run takes `_2`), with
`tags: [market, ai-capex, themes, report]`, `date` and `watch_next_row` (both
row numbers) in the frontmatter. Sections: Verdict, Numbers, What moved it,
Falsifiers and next, Gaps, How to apply. Set the rows' `vault` field to that
path before the `put`. Do not append to `AI Capex run logs archive.md` (it is
history only). The user has asked for this twice; it matches the risk-regime
and india-macro reports in `docs/graph_vault_notes.md`.
