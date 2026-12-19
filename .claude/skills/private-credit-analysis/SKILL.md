---
name: private-credit-analysis
description: Refresh ontology/private-credit-stress-domain.json -- is private credit in contained stress, sector stress or a systemic (2008-like) crisis, and how much of it runs through AI-datacenter lending. Read off BDC redemptions and gating, defaults and non-accruals, datacenter-project spreads and tenant risk, and the bank and insurer transmission channels. Use when asked "is there a private credit crisis", "run the private credit analysis", "private credit vs 2008", "BDC redemptions", or on a Blue Owl / Apollo / BDC print, a fund gate, or an AI-datacenter financing event.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-12-19
---

# Private-credit analysis

Refreshes the `watch_next` of `ontology/private-credit-stress-domain.json`.
Terminal node `private_credit_verdict`, with three regimes: **contained**,
**sector stress**, **systemic**. It is fed by `stress_fragility` (the base)
and `systemic_spillover` (losses reaching bank credit lines and insurer
books); `systemic_spillover` needs a `private_credit_trigger_event`
(`collapses_to`) with fragility as the `amplifies` term.

Read `docs/graph_run_card.md` first: pre-flight, sourcing discipline,
`watch_next` authoring rules, close-out. This file is only what is specific
to this graph.

## Pre-flight (already run)

The output below covers the card's §0, §0.5 (the question) and §1 steps 1-3
and 5, plus freshness. Don't rerun those commands unless a step says FAILED
or `_omitted` names something you need. Still yours: scoring the prior
falsifier (§0.5), the live plug owners' reads (a DEAD owner is not a source),
calendar `--full` notes, and deleting any reminder marked DELETE.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh private-credit-stress "Private Credit Report_" 'private.credit|bdc|blue.owl|credit' --plug-heads`

## The structural distinction that must survive the run

**A fragile base with no trigger reads as sector stress, not a crisis.**
Gating, wider defaults and wider datacenter spreads raise `stress_fragility`.
A crisis needs a `private_credit_trigger_event`: a gate cascade, an AI tenant
lease non-renewal, a bank credit-line pullback or insurer forced selling.
Say which, and if no trigger fired, say that.

**An early warning is not a trigger.** `meta.how_to_read.early_warnings` pairs
each trigger with the step before it. Funds paying pro rata at their 5% cap is
`redemption_gating`; `fund_gate_cascade` needs a suspension, a payout under the
cap, or loans sold at a discount to pay a tender. Banks selling AI construction
loans is `ai_project_loan_discount`; `bank_credit_line_pullback` is about lines
to funds. Report the step and say the trigger has not fired.

Keep three things apart:

- **Private vs public credit.** Public HY/IG (`corporate_credit_spreads`,
  plugged from `us-macro-domain.json`) can be tight while private marks are
  stale. Tight public spreads mean this is not yet a market-wide credit
  event, not that private marks are right.
- **2008 comparison.** Test the channel, not the headline: 2008 was
  deposit-funded bank leverage on mortgage derivatives, ~25% recoveries and
  a wholesale run. Here the loans are mostly senior with ~65% recoveries in
  CLOs, BDCs are low-levered, and the open channels are opacity, gated
  retail vehicles, bank lines to funds and unmarked insurer holdings. Score
  `gfc_2008_benchmark` on which of those channels is actually filling in.
- **AI-linked vs software-linked stress.** Software borrowers (AI
  disruption) and AI-datacenter projects (single-tenant leases) are two
  different sources of loss. Report each.

## Numbers: query the store first, fetch only the gap

Public series come from stored loaders; private-credit figures have no feed.

```
mac graph_metrics load_us_macro          # HY/IG OAS, yields, fed funds
mac graph_metrics get corporate_credit_spreads hy_oas
mac graph_metrics get us_treasury_yields
```

HY/IG and Treasury yields come from the plugs; do not re-search them. For
everything else, search, then store the figure with `record <node> <metric>
<date> <value> <unit> <source> [--confidence contested]`. Dollar figures on
bank exposure differ by definition ($56B for direct vehicles to ~$1.4T
broad): quote the definition with the number. Redemption percentages differ
by fund (`bdc_redemption_requests`) and by measure (requested vs honoured).
Store both and mark `contested`.

Prefer primaries over the wire: BDC 10-Qs and 8-Ks (non-accruals, PIK,
redemptions), Fitch and KBRA default reports, BIS and BoE FSR, Fed H.8
(loans to nondepository financial institutions), IMF GFSR, Treasury par.

Where the primaries answer:

- **Fund ratios:** `https://data.sec.gov/api/xbrl/companyfacts/CIK<10 digits>.json`
  (curl, generic User-Agent) has NAV per share, PIK income, total investment
  income and asset coverage. Debt/equity = 1/(coverage - 1). Quarterly PIK is the
  nine-month figure less the six-month one. CIKs: BCRED 1803498, OCIC 1812554,
  OTIC 1869453, OBDC 1655888, ARCC 1287750, FSK 1422183, ADS 1837532,
  ASIF 1918712, HLEND 1838126.

- **Filing text:** `www.sec.gov/Archives` refuses bare curl; use the `web-fetch`
  agent. List filings with `https://data.sec.gov/submissions/CIK<10 digits>.json`.
  The final SC TO-I/A gives shares tendered and accepted; the tender letter
  (8-K or SC TO-I/A exhibit) gives the estimate weeks earlier.

- **Bank lending:** Fed H.8 line 26, `https://www.federalreserve.gov/releases/h8/current/default.htm`.

- **Listed BDC P/NAV:** yfinance close over the XBRL NAV per share.

## Name sweep: search these every run, before judging triggers

Run one dedicated `extended` search per line, in one turn, covering the time
since the last `watch_next` row.

| Name | Search for |
|---|---|
| Blue Owl | redemption requests and gating (OTIC, OCIC), default rate, Hyperion/Meta financing, Oracle-linked bond price |
| Apollo / Ares / Blackstone BCRED / KKR | redemptions, gates, non-accruals, NAV markdowns |
| Listed BDCs | P/NAV, dividend cuts, non-accruals (ARCC, OBDC, FSK, MAIN) |
| Meta / Oracle / OpenAI leases | lease renewal, residual-value guarantees, disputes, tenant credit |
| CoreWeave / neoclouds | refinancing, loan and bond pricing, CDS |
| Banks and insurers | bank loans to private credit, SRTs and AI-loan sales, insurer private holdings, regulator statements (Fed, BoE, BIS, IMF) |

- One line per name, including "nothing new since <date>".
- Check each hit against the triggers in `meta.how_to_read.triggers`.
- Mark anonymous-source and aggregator figures as such.

## What the numbers are, per lens

- **Liquidity** -- `bdc_redemption_requests` (vs the 5% gate), `redemption_gating`,
  `bdc_discount_to_nav`, `private_mark_opacity`, `fund_liquidity_buffer` (multiple
  of the quarterly tender), `semi_liquid_fund_inflows`. `redemption_gating` and requests
  loop on each other: a gate raises next quarter's queue.
- **Credit quality** -- `private_credit_default_rate`, `nonaccrual_rate`,
  `pik_income_share` (PIK masks non-accruals), `borrower_negative_fcf_share`,
  `software_borrower_exposure`, `recovery_rate`, `amend_and_extend_share`,
  `small_borrower_default_rate`, `bdc_dividend_coverage`.
- **AI exposure** -- `ai_datacenter_credit_concentration`,
  `datacenter_bond_spreads`, `neocloud_refinancing_risk`, `ai_project_loan_discount`
  (sold vs only marketed), `ai_tenant_payment_deferral`, plus the plugs
  `ai_counterparty_cds` and `ai_credit_stress_breadth` (counterparty-only
  widening is contained; a hyperscaler-basket widening is systemic).
  **Attribute a CDS or spread print to the right issuer.**
- **Transmission** -- `bank_lending_to_private_credit`,
  `insurer_private_credit_holdings`, `fund_leverage`, `insurer_rating_pressure`.
- **Macro** -- plugs `fed_funds_rate`, `us_treasury_yields`,
  `corporate_credit_spreads`, `us_jobs_data`.

Proxy numbers on the nodes are secondary-source readings, not backtested
thresholds; quote them that way.

## Cross-graph housekeeping

- Plugs: `hyperscaler_capex`, `private_credit_datacenter_lending`,
  `ai_infra_debt_issuance`, `ai_capex_bubble_risk`, `circular_ai_financing`
  from `ai-capex-cycle-domain.json`; `ai_counterparty_cds`,
  `ai_credit_stress_breadth` from `ai-capex-bubble-domain.json`;
  `corporate_credit_spreads`, `fed_funds_rate` from `us-macro-domain.json`;
  `us_treasury_yields` from `us-rates-fiscal-domain.json`; `us_jobs_data`
  from `us-labor-domain.json`. Read the owner rows before the web.
- A private-credit run usually moves the AI-capex graphs' financing nodes:
  `private_credit_datacenter_lending` and `ai_counterparty_cds` are owned
  there, so note the debt if you found a newer print than the owner holds.
- The graph is compact one-object-per-line JSON. Splice; never
  `json.dump(indent=2)`.

## Validate

```
uv run python scripts/merge_graphs.py --validate \
  ontology/private-credit-stress-domain.json ontology/ai-capex-cycle-domain.json \
  ontology/ai-capex-bubble-domain.json ontology/us-macro-domain.json \
  ontology/us-rates-fiscal-domain.json ontology/us-labor-domain.json
```

## Summary format

Close every run's summary in two labelled parts:

**Quantitative part:** the numbers read from outside, each dated, sourced and
marked primary or secondary: redemptions requested vs honoured, defaults,
non-accruals/PIK, datacenter spreads and CDS, bank/insurer exposure with its
definition, HY/IG and yields. No judgment here.

**Qualitative part (using nodes and edges):** the regime (contained / sector
stress / systemic) by node id, which lens moved, whether a trigger fired,
which 2008 channels are or are not filling in, and whether the reads agree
with the edge signs. End with the verdict and the falsifier.

## Close out: the vault note is a dated report

Save each run as a new note `Market/Themes/Private Credit Report_<YYYY-MM-DD>.md`
(`mac vault write`; a same-day second run takes `_2`), with
`tags: [market, private-credit, themes, report]`, `date` and `watch_next_row`
in the frontmatter. Sections: Verdict, Numbers, What moved it, Falsifiers and
next, Gaps, How to apply (for a capital-preservation reader: what to avoid
or hold, not what the next run checks). Set the row's `vault` field to that
path before the `put`.
