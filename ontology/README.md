# ontology/

Standalone reference graphs — macro regimes, sector signal maps, and
institutional/functional domains (RBI) — all on
the same `meta` / `relation_types` / `nodes` / `edges` schema. Company-
specific value graphs and the generic `accounting-fundamentals-domain.json`
base graph they feed live in `../stock_knowledge_graphs/` instead. None
of these files are consumed by the codebase; they're reference material,
each tracked in git with its own commit per update.

See each file's `meta.frame` for the primary source of truth on what it
covers; this file is the maintained per-file index, kept in sync whenever
a graph is added or its shape changes materially. `CLAUDE.md` (repo root)
points here instead of repeating these summaries.

The Obsidian vault mirrors this index as domain hubs: `Market/INDEX.md` in the vault, one note per graph domain. Check them against this directory with `uv run python scripts/vault_hubs.py` (reports missing graph paths, unmentioned graphs, unresolved links, unlinked trackers).

## Run skills for the living graphs

Several of these graphs are re-run on a cadence rather than read as standing
reference, and each has a user-invocable skill that drives the run
(`skills/<name>/SKILL.md`, symlinked from `.claude/skills/`):

| skill | graph(s) |
|---|---|
| `/india-market-open-signal` | `india-market-open-signal-domain.json` |
| `/kospi-open-signal` | `kospi-open-signal-domain.json` |
| `/us-market-open-signal` | `us-market-open-signal-domain.json` |
| `/fed-rate-hike-odds` | `fed-rate-hike-signal-domain.json` |
| `/dxy-rise-odds-signals` | `dxy-rise-signal-domain.json` |
| `/ai-capex-cycle-n-bubble` | `ai-capex-cycle-domain.json` + `ai-capex-bubble-domain.json` |
| `/private-credit-analysis` | `private-credit-stress-domain.json` |
| `/fii-dii-flow-outlook` | `fii-flows-domain.json` + `index-inflows-domain.json` |
| `/weekly-india-signal` | `weekly-india-signal-domain.json` |

Each skill carries only what is specific to its graph — which nodes hold a
live print, where it comes from, what the regime question is. The shared
part (pre-flight, plug-owner-before-websearch, sourcing discipline,
`watch_next` authoring rules, validation / commit / calendar / memory
close-out) lives once in `../docs/graph_run_protocol.md`.

## us-macro-domain.json

A **separate, standalone graph** — not part of the stock-tracker
vocabulary (`skills/stock-tracker/stock-tracker-domain.json`) and on its
own schema (`meta` / `relation_types` / `nodes` / `edges`, not `terms` /
`relations`). It's a US-policy-centric map of the global macro backdrop
(Fed / BoJ policy rates, real rates, Treasury yields, the dollar, gold,
crude, US inflation / jobs / manufacturing, AI-capex borrowing, INR) with
typed, signed, confidence-tagged causal edges. Reference material for
macro-regime calls; nothing in the codebase consumes it. The housing
cluster lives in `us-housing-domain.json` (below); this graph imports
`us_house_prices`, `us_housing_construction`, `mortgage_delinquencies` and
`us_housing_bubble_risk` as `external_plug` and keeps the edges into its own
nodes. `us_inflation` and `us_shelter_inflation` are imported the same way
from `us-inflation-domain.json` (below), and `us_manufacturing_data`,
`us_services_activity` and `us_consumer_spending` from
`us-activity-domain.json` (below), and the yields, curve, term premium, real
rate and deficit from `us-rates-fiscal-domain.json` (below). `us_treasury_yields lowers
us_consumer_spending` is the mortgage-rate channel (30y rates price off
the 10y UST) into household discretionary cash flow, distinct from the
corporate cost-of-capital channel already feeding `ai_borrowing`. Same rule:
tracked in git, an update needs its own commit.

## us-inflation-domain.json

The **owner of the US inflation nodes**: `us_inflation`, `us_headline_cpi`,
`us_core_cpi`, `us_core_pce`, `us_shelter_inflation`,
`us_core_services_ex_housing`, `us_core_goods_prices`, `us_tariff_rate`,
`us_ppi`, `us_import_prices` and `inflation_expectations`, with the edges among them. `us-macro-domain.json`
and `fed-rate-hike-signal-domain.json` import what they use as
`external_plug` and keep the edges from their own nodes (oil, wages, the
dollar, house prices) and into them (policy, real rates, gold). Merge with
those to trace a driver through to policy. Stored CPI / PCE series stay on
`us_inflation`; the component nodes carry no series yet.

## us-labor-domain.json

The **owner of the US labour nodes**: `us_jobs_data`, `us_wage_growth`,
`us_jobless_claims`, `us_payrolls`, `us_unemployment_rate`,
`us_participation_rate`, `us_labor_supply_growth`, `us_job_openings`,
`us_quits_rate`, `us_eci` and
`us_productivity`, with the edges among them. `us-macro-domain.json` and
`fed-rate-hike-signal-domain.json` import `us_jobs_data` and
`us_wage_growth` as `external_plug` (`dxy-rise-signal-domain.json` only
`us_jobs_data`) and keep the edges to their own nodes. Merge with those to
trace a driver through to policy. Stored labour series stay on
`us_jobs_data` and `us_jobless_claims`; the new nodes carry no series yet.

## us-activity-domain.json

The **owner of the US activity nodes**: `us_manufacturing_data`,
`us_services_activity`, `us_consumer_spending`, `gdp_nowcast`,
`us_retail_sales` and `us_industrial_production`, with the edges among them.
`us-macro-domain.json` and `fed-rate-hike-signal-domain.json` import what
they use as `external_plug` and keep the edges to their own nodes;
`silver-price-action`, `india-macro`, `ai-capex-bubble` and
`global-financial-crisis-2008` import single nodes. Stored series stay on
`us_services_activity` and `gdp_nowcast`; the two new nodes carry none yet.

## us-rates-fiscal-domain.json

The **owner of the US rates and fiscal nodes**: `us_treasury_yields`,
`us_2y_yield`, `us_2s10s_spread`, `us_term_premium`,
`us_real_interest_rate`, `us_fiscal_deficit` and
`us_treasury_auction_demand`, with the edges among them. Every graph that uses
one of these ids imports it from here as `external_plug` and keeps the edges
to its own nodes (`fii-flows` also keeps two mirrored internal edges). Merge
it with `us-macro-domain.json` or the Fed graph to trace the policy path
through the curve. Stored series stay filed under `us-macro-domain.json` in
`graph_metrics`; auction demand carries none yet.

## us-housing-domain.json

The **owner of the US housing nodes**: `us_house_prices`,
`us_housing_affordability`, `us_existing_home_sales`, `us_housing_inventory`,
`us_housing_construction`, `mortgage_delinquencies` and terminal
`us_housing_bubble_risk` (stretched prices need rising delinquencies to
burst), with the edges among them. `us_mortgage_rate` is plugged from the Fed
graph, which in turn imports `us_house_prices` from here. Merge it with
`us-macro-domain.json` for the effects on spending, jobs, shelter inflation
and financial conditions. `us_house_prices` / `mortgage_delinquencies` share
ids with the 2008 GFC graph.

## fii-flows-domain.json

A **standalone graph** on the same schema, with a living `watch_next`
section (overwritten per run; still its own commit). Maps the odds of
foreign portfolio (FII/FPI) buying in Indian listed equity — push factors
(global cost of capital, risk appetite), the EM-allocation scaler, India
pull factors (growth, earnings, INR, policy), valuation, and
microstructure. Two within-EM rotation channels sit on top of the
EM-allocation scaler: `china_allocation_shift` and `ai_trade_rotation`
(India as the non-AI market -- an AI-trade unwind, via `ai_borrowing`
imported from `us-macro-domain.json` as `external_plug`, diverts EM money
from Taiwan/Korea to India). `fii_index_futures_positioning` splits the
derivatives leg out of `fii_positioning`, fed from NSE participant-wise OI
(`fii_dii.py oi` -> `participant_oi`). Reference material only — nothing in the codebase
consumes it.

## large-cap-bank-domain.json

A **standalone graph** on the same schema as `fii-flows-domain.json`,
with a living `watch_next` section. Maps what sets a large-cap bank stock
price — business model (NIM, deposit franchise, loan growth, fee /
treasury income, efficiency), asset quality & capital, compliance &
governance (the RBI-supervisory-standing channel), macro backdrop, and
market feeling (sentiment, surprise, guidance credibility, FII / index
positioning, relative valuation); it adds two domain-specific relations,
`erodes` and `calibrates`. Reference material only — nothing in the
codebase consumes it.

## india-macro-domain.json

Another **standalone graph** on the same schema. Maps the real-economy
engine underneath the outcome nodes `fii-flows-domain.json` treats as
given (`india_gdp_growth`, `india_cpi_inflation`,
`india_current_account_deficit`, `india_fiscal_deficit`) — the demand
side (rural vs urban consumption, real wages, consumer credit), the
investment side (capacity utilisation, corporate balance-sheet health,
private vs government capex), the credit channel (bank credit growth,
the NPA/asset-quality cycle), supply-side activity (manufacturing/services
PMI, IIP), the fiscal channel (GST collections, tax buoyancy) and the
external channel (exports/imports). Imports `india_gdp_growth`,
`india_cpi_inflation`, `india_current_account_deficit`,
`india_fiscal_deficit` and `political_policy_stability` from
`fii-flows-domain.json`, `crude_oil_price` / `inr_strength` from
`us-macro-domain.json`, `us_manufacturing_data` from
`us-activity-domain.json`, and `gsec_yield_level` (the 10y G-sec, added
2026-11-01: repo / CPI / fiscal / rupee in, `bank_credit_growth` out) from
`large-cap-bank-domain.json`, plus its two market legs added 2026-11-05 --
and `fpi_india_debt_flows` (foreign G-sec demand, from
`capital-outflow-destination-domain.json`) -- as `external_plug` nodes, per the cross-graph reuse convention below.
**2026-12-14: the former `rbi-functions-domain.json` was merged into this file** (62 nodes / 85 edges: RBI mandates, policy
instruments, banking and NBFC regulation, currency, payments oversight, financial stability, banker-to-government; terminal
`financial_system_and_monetary_conditions`; map under `meta.how_to_read.rbi_functional_map`). `rbi_policy_rate` and
`open_market_operations` are now native here, so the old plug nodes are gone; the `external_plug` fields in every other graph
that named the RBI file now name this one. Three `us-macro-domain.json` plugs (`fed_funds_rate`, `us_dollar_index`,
`global_risk_sentiment`) came with it, and `exchange_rate_intervention -> inr_strength` still feeds back out. 92 nodes / 141 edges. Has
a living `watch_next` section (regime / net_read / broadening_now /
fragile_now / cross_graph_ecb_boj / triggers), overwritten per run from a
live data pull. Reference material only — nothing in the codebase
consumes it.

## nri-deposit-reserve-route-domain.json

Another **standalone graph** on the same schema, with one living
section, `watch_next` (in the SQLite store; its `live` sub-key is a dated
snapshot of what has actually happened with the scheme, beside the
forward triggers) — plus a fixed
`precedent_2013` reference block. Maps the **risks** of topping up
India's FX reserves by attracting NRI foreign-currency deposits and
swapping them with the RBI (the June 2026 special FCNR(B) window; the
2013 playbook) — reserve quality (gross headline vs short-term external
debt, borrowed-vs-earned), the redemption cliff → rollover →
pro-cyclical drain chain, the distress-signal → self-fulfilling-
speculation loop, psychological-level defence (one-way-bet option, REER
overvaluation, ammunition depletion, disorderly break), remittance →
debt reclassification, the quasi-fiscal subsidy cost, and the
domestic-liquidity fork (unsterilised inflation impulse vs sterilisation
cost + spillover onto banks with no FCNR(B) book). Adds three
domain-specific relations, `masks`, `invites` and `obligates`. Reference
material only — nothing in the codebase consumes it.

## fed-rate-hike-signal-domain.json

Another **standalone graph** on the same schema, with a living
`watch_next` section. It's `us-macro-domain.json` re-centred on the
policy decision itself: the odds of a rate HIKE at the next FOMC meeting.
The India / rupee branch is dropped as out of scope, and a US
household-transmission block is added — `us_mortgage_rate` (30y fixed =
10y UST + MBS spread), `housing_activity`, `us_house_prices` (imported
from `us-housing-domain.json`),
`us_shelter_inflation` (~a third of core CPI, the slow feed that decides
when core inflation falls; imported, with `us_inflation` and
`inflation_expectations`, from `us-inflation-domain.json`) — because the mortgage rate is the main
channel by which a rate move reaches the real economy. It also adds the
decision-signal nodes the parent graph folds away: `fed_hike_probability`
(the outcome), `fed_communication` (the Chair / minutes / dots channel),
`taylor_rule_prescription` (the quantitative benchmark, via a
`calibrates` relation borrowed from `large-cap-bank-domain.json`),
`market_policy_path` (OIS curve; its near-meeting slice *is* the hike
odds), `gdp_nowcast` and `us_consumer_spending` (both imported from
`us-activity-domain.json`), and
`fed_balance_sheet_runoff` (the balance sheet as the second lever, runoff or
reserve purchases), `neutral_real_rate`, `fomc_voter_composition` and
`bank_lending_standards`. `meta.how_to_read`
splits drivers into `hawkish_signals` vs `dovish_offsets` and names the
self-damping loop `fed_hike_probability → market_policy_path →
us_treasury_yields → us_mortgage_rate → housing_activity → jobs / GDP →
fed_dual_mandate`. Reference material only — nothing in the codebase
consumes it.

## dxy-rise-signal-domain.json

A **standalone graph** on the same schema, with a living `watch_next`
section. Terminal node `dxy_rise_probability` (odds the US dollar index is
higher in ~1 month). DXY is 57.6% EUR and 13.6% JPY (`dxy_basket_composition`),
so the Fed leg (`fed_hike_probability`, imported from
`fed-rate-hike-signal-domain.json`), the ECB leg (`ecb_policy_decision`,
`eur_usd` from `ecb-policy-domain.json`) and the BoJ leg
(`boj_hike_probability` from `boj-policy-domain.json`) all meet in
`rate_differential_vs_g10`. Native non-rate drivers: `us_growth_exceptionalism`,
`safe_haven_demand`, `dollar_funding_stress`, `cftc_usd_positioning`,
`us_dollar_demand_for_treasuries` and `term_premium_regime` (yield up with
the dollar down). Other `external_plug` nodes come from `us-macro-domain.json`.
Reference material only -- nothing in the codebase consumes it.

## market-signals-dashboard-domain.json

A **standalone graph** on the same schema modelling the Market Signals
dashboard itself, not a market. Terminal node `market_signals_dashboard`.
Each of the six tiles traces upstream: `watch_next` row -> source graph ->
run skill -> cadence node (`daily`, `weekly`, `market_morning`,
`event_driven`), with `stale_rule` (each tile's `stale_days`) gating every
pill. `stock_tracker/utils/market_tiles.py` loads the tiles for the fill
script and the terminal view (`market_tui`). Structure only; live values stay in `watch_next`. The Fed and AI
rotation cadences are inferred from skill descriptions, not authored, and
the graph says so. Records that `/fii-dii-flow-outlook` and
`/ai-capex-cycle-n-bubble` write graphs no tile reads. Reference material
only -- nothing in the codebase consumes it.

## ecb-policy-domain.json

The **euro-area analogue of `fed-rate-hike-signal-domain.json`** — a
standalone graph on the same schema, living `watch_next`, terminal node
`ecb_policy_decision` (direction + odds of the next ECB Governing Council
rate move). Topology derived from the euro-area regime, not copied from
the Fed graph. Shares `external_plug` ids with `us-macro-domain.json`
(the `eur_usd` ↔ `us_dollar_index` bridge is two-way). Reference material
only — nothing in the codebase consumes it.

## boj-policy-domain.json

The **mirror of `fed-rate-hike-signal-domain.json` for Japan** — a
standalone graph on the same schema, living `watch_next`, terminal node
`boj_hike_probability` (odds of a hike at the next BoJ Monetary Policy
Meeting). The topology is derived from Japan's actual regime, not
copied: because the BoJ is normalising *out* of ZIRP, the decisive node
is `sustainable_wage_price_cycle` — is 2%+ inflation self-sustaining via
wages → consumption → services prices, or one-off imported cost-push —
fed by a wage block (`shunto_wage_round`, `nominal_wage_growth`,
`real_wage_growth_jp` turning positive = the green light,
`sme_wage_passthrough` as the breadth test, `labour_market_tightness`)
and a domestic-price block (`services_prices`,
`japan_underlying_inflation` = BoJ's trimmed-mean measures, `tokyo_cpi`
as the leading print, `corporate_pricing_behaviour` as the regime-change
variable, `tankan_survey`). The yen is a two-sided *policy* variable, not
just an output: a weak `usd_jpy` raises both `import_price_inflation` and
`yen_weakness_political_pressure` (a hike driver with no Fed analogue),
while a disorderly carry unwind (`carry_trade_positioning` →
`global_risk_sentiment`) **gates** the hike — a new `gates` relation for
the Aug-2024 "Ueda put" veto. FX intervention sits with the MOF
(`mof_fx_intervention`), a separate lever from the rate-setting board.
`jgb_purchase_taper` is the second policy lever, constrained by
`jgb_market_functioning` (BoJ owns ~50% of JGBs). It owns `usd_jpy`,
`boj_policy_rate` and `carry_trade_positioning`; the us-macro and Fed graphs
import all three (dxy and kospi import `usd_jpy`). Six nodes
(`fed_funds_rate`, `us_treasury_yields`, `global_risk_sentiment`,
`crude_oil_price`) are imported as `external_plug` from
`us-macro-domain.json`. `meta.how_to_read` splits `hawkish_signals` /
`dovish_offsets` and names four loops (`yen_stabilising`, `carry_veto`,
`wage_price_virtuous`, `fed_gate`). Reference material only — nothing
consumes it.

## equity-drawdown-classifier-domain.json

A **standalone graph** on the same schema, with a living `watch_next`
section — a cross-asset differential diagnosis for an equity drawdown,
central node `equity_drawdown` (classified) → `overlay_response` (the
exposure action the diagnosis dictates). Read the graph
— `meta.frame`, `meta.how_to_read` and the `classifies` /
`implies_persistence` / `dictates_response` edges carry the rest.
Reference material only; nothing in the codebase consumes it.

## india-market-open-signal-domain.json

Another **standalone graph**, but on a distinct footing from the
macro/sector/company graphs above: it is a same-day event signal, not a
durable regime map, and its `as_of` should be treated as expiring at the
next NSE session rather than carrying forward. Terminal node
`nifty_opening_gap` (today's open) plus `post_decision_reaction_gap` (the
following session's open, for a live global rate-decision day). Imports
`fed_funds_rate` / `us_treasury_yields` / `us_dollar_index` /
`crude_oil_price` / `gold_price` / `global_risk_sentiment` /
`em_capital_flows` from `us-macro-domain.json` as `external_plug`. Maps
how last night's US equity close and macro backdrop transmit into
today's NSE pre-open (`gift_nifty` as the live tradable proxy,
sector-differentiated via `it_sector_open_beta` / `oil_import_sensitivity`
/ `bank_rate_sensitivity`, funded by `fii_dii_cash_flow_today`,
corroborated by a `fii_dii_flow_trend` node carrying the recent sessions'
net FII/DII cash flow), with `fomc_decision_timing` as a `gates` node
that structurally defers the actual decision's impact to the *next*
session's open, since the Fed's 2pm ET announcement lands after NSE
hours close.

The domestic derivative tape is modelled by three nodes that must be read
together: `fii_derivative_positioning` (the flow -- FII net index-futures
OI), `nifty_futures_basis` (the futures leg's price footprint, near-month
future minus cash in index points) and `option_chain_positioning` (the
options leg -- call/put walls, PCR on OI, max pain). `nifty_futures_basis`
`determines` the gap arithmetically with a NEGATIVE sign and `calibrates`
`gift_nifty`: a futures-quoted level, GIFT included, must have the basis
netted off before it states an implied cash open, and comparing GIFT with
the Nifty *cash* close double-counts the carry. That error inverted the
2026-10-01 gap call, which is why `gift_nifty`'s definition and
`meta.how_to_read.basis_check` now say so explicitly. The
`option_chain_positioning` -> `fii_derivative_positioning` `corroborates`
edge carries a warning that the two legs are one position read twice, not
two independent confirmations; a direct basis -> chain edge was
deliberately omitted because it created a spurious 3-cycle out of two
shared-driver edges.

Price levels live in `nifty_price_structure` (support/resistance, the
sequence of tops, position vs key moving averages, RSI). It is kept
separate from `option_chain_positioning` on purpose: one derives its
levels from traded price, the other from written open interest, so when
both name the same level -- 22,700 on 2026-10-01 was max pain, the
biggest near-money call wall and chart resistance at once -- the
agreement is a real second confirmation, unlike the futures/options legs
of `fii_derivative_positioning`, which are one position seen twice.

Every `watch_next` key -- in `current_reads.nodes` and in both
`would_confirm_*` blocks -- is a real node id, with no exceptions: the
former `nifty_fno` container was split so that `nifty_futures_basis`,
`option_chain_positioning` and `fii_derivative_positioning` each carry
their own live print, their own `source` line, and a `cross_read` line
naming the siblings they must not be double-counted against. A former
`adr_parity` key was dropped -- it read "not verified this run" on every
run and no node backed it; reviving ADR-vs-domestic parity would need its
own node rather than a placeholder. The F&O expiry schedule lives in
`watch_next.flags.expiry_schedule`, since it is a data-quality fact about
the calendar rather than a read of any node.

FII/DII and participant-wise F&O OI now come from this repo's own
`stock_tracker/utils/fii_dii.py` (NSE `fiidiiTradeReact` and the
participant-OI archive) and the F&O structure from the NSE UDiFF
bhavcopy, both primary; `meta.resources.fii_dii_flow_data` records that
this supersedes the earlier manual 5paisa/Kotak-Neo cross-check capped at
10 sessions, and warns that the market-watch calendar's auto-generated
Thursday expiry events are wrong (NSE weeklies are Tuesdays -- verify the
expiry from the bhavcopy's `XpryDt` values). Adds four relations beyond
the base set, `transmits_to`, `gates`, `calibrates` and `constrains`, all
reused verbatim from the shared `taxonomy.json` vocabulary rather than
invented. Living `watch_next` (session / regime / current_reads /
would_confirm_gap_up / would_confirm_muted_or_reversal / flags /
sources), meant to be re-run each market morning rather than treated as a
standing reference graph. Nothing in the codebase consumes it.

## kospi-open-signal-domain.json

The Korea counterpart of `india-market-open-signal-domain.json`, same
same-day footing (`as_of` expires at the next KRX session). Terminal node
`kospi_opening_gap` (09:00 KST open). Two independent gauges anchor it:
`kospi200_night_futures` (the KRX night session, 18:00-06:00 KST, read
against its own day close, with `kospi200_futures_basis` calibrating it)
and `ewy_overnight_residual` (EWY's US-close move in won terms minus
KOSPI's own same-day move, calibrated by `usd_krw_spot`).
`krx_pre_open_auction` (08:30-09:00 KST) `determines` the open and
outranks both once it settles. `memory_chip_heavyweights` (Samsung
Electronics, SK hynix) carries the chip channel from
`tech_semis_futures_beta`, `hyperscaler_capex`, `hbm_price` and
`china_compute_decoupling`. `heavyweight_results_gap` covers
stock-specific news after 06:00 KST. The flow and stress side is
`foreign_net_flow_korea` (in a loop with `usd_krw_spot`),
`retail_credit_leverage` (an untested amplifier for forced margin selling),
`korea_vkospi`, `market_stabilization_backstop` (FSC / stabilization fund
/ NPS) and `krx_price_limit_mechanics` (sidecar, circuit breakers).
Unlike the India graph there is no FOMC timing gate, because a 2pm ET
statement lands inside the night session before the open. Plugs:
`us_overnight_equity_close` (india-market-open), `us_equity_futures` and
`tech_semis_futures_beta` (us-market-open), `fed_funds_rate`,
`us_treasury_yields`, `us_dollar_index`, `usd_jpy`,
`global_risk_sentiment` and `em_capital_flows` (us-macro), `hbm_price` and
`hyperscaler_capex` (ai-capex-cycle), and `china_compute_decoupling`
(ai-capex-bubble). 25 nodes / 32 edges, created 2026-11-06 from that
morning's call (night futures -7.87%, EWY residual ~-7%). Living
`watch_next` in the store, first row 390. Run by `/kospi-open-signal`.

## us-market-open-signal-domain.json

The mirror image of `india-market-open-signal-domain.json`, same
same-day-event footing (not a durable regime map, `as_of` expires at the
next US session). Terminal node `sp500_opening_gap` (today's 9:30am ET
open) plus `intraday_data_reaction_drift` (how a premarket data surprise
keeps playing out after the open, same session — unlike the India
graph's decision impact, which gets deferred to the *next* session).
Imports `fed_funds_rate` / `us_treasury_yields` / `us_dollar_index` /
`crude_oil_price` / `gold_price` from `us-macro-domain.json` as
`external_plug`, reusing the same node ids as the India graph so
`merge_graphs.py --trace` can compare both graphs' reads of the same
underlying rate/yield/dollar/crude backdrop. Maps how the Asia close
(`asian_equity_close`), the still-live European session
(`european_equity_session`), and pre-market US futures
(`us_equity_futures`, the direct analog of `gift_nifty`) transmit into
today's open, sector-differentiated via `tech_semis_futures_beta` (Nasdaq
beta to the Asian chip supply chain — the reverse-direction analog of the
India graph's `it_sector_open_beta`) / `energy_sector_premarket_beta` /
`rate_sensitive_sector_premarket`. The key structural contrast with the
India graph: `economic_data_release_timing` is a `gates` node whose
effect runs the *opposite* way from `fomc_decision_timing` — a scheduled
8:30am ET macro print (CPI/jobs/PCE/retail sales) lands a full hour
*before* the 9:30am ET open and so transmits directly into today's gap,
where an FOMC decision (2pm ET, mid-session) cannot; `fomc_blackout_period`
is a separate `gates` node that instead vetoes `overnight_fed_speak`
outright during the ~10-day pre-meeting blackout. Living `watch_next`
(regime / current_reads / would_confirm_gap_up / would_confirm_muted_or_
reversal / flags), meant to be re-run each US premarket session rather
than treated as a standing reference graph. Nothing in the codebase
consumes it.

## weekly-india-signal-domain.json

A **weekly signal graph**, run Saturday or Sunday by `/weekly-india-signal` over the last five NSE sessions. Terminal node `india_weekly_signal`: whether the week's move was backed by cash flow, breadth and the outside world, and which way it leans into the next. Seven checks feed it -- Brent, FII positioning, DII positioning, Nifty Bank, Nifty IT, the AI-rotation trade and the rupee -- through native weekly nodes (`brent_weekly_move`, `fii_weekly_cash_net`, `fii_weekly_futures_net_change`, `dii_weekly_cash_net`, `nifty_bank_weekly_return`, `nifty_it_weekly_return`, `ai_hardware_weekly_move`, `usd_inr_weekly_move`) and four syntheses (`external_backdrop_weekly`, `domestic_flow_balance_weekly`, `foreign_conviction_weekly`, `leadership_breadth_weekly`). Mostly plugs: `fii_dii_cash_flow_today`, `fii_dii_flow_trend`, `fii_derivative_positioning`, `it_sector_open_beta` and `bank_rate_sensitivity` from `india-market-open-signal-domain.json`; `domestic_dii_flows`, `fii_equity_flows`, `ai_trade_rotation` and `india_vix` from `fii-flows-domain.json`; `crude_oil_price`, `inr_strength`, `us_treasury_yields` and `global_risk_sentiment` from `us-macro-domain.json`; `rbi_policy_rate` from `india-macro-domain.json`; `narrative_pessimism_crowding` from the IT sector graph. Two edges carry the lessons of the first week: `fii_weekly_futures_net_change masks fii_weekly_cash_net` (a derivatives-led lift) and `fii_weekly_cash_net contradicts ai_trade_rotation` (no rotation into India without cash buying). 34 nodes / 49 edges, created 2026-10-18; validates clean merged with its plug owners. `meta.checks` maps each check to its nodes. Living `watch_next` in the store; first row 2026-10-18. Run log goes to `Market/weekly-india-signal/` in the vault.

## ai-capex-cycle-domain.json

Another **standalone graph** on the same schema, with a living
`watch_next` section (regime / supports-expansion / would-flip / flags).
Terminal node `ai_capex_cycle_trajectory` (does the AI-infrastructure
buildout keep expanding, plateau, or draw down over the next 4-8
quarters), with `ai_capex_bubble_risk` and `ai_capex_digestion_risk` as
the two failure-mode reads feeding it. Six lenses: demand / revenue
justification (`ai_compute_demand`, `frontier_training_compute`,
`inference_demand`, `ai_agent_deployment`, `scaling_law_returns`,
`model_efficiency_gains` vs `jevons_demand_response`, `ai_end_user_revenue`,
`token_price_deflation`, `open_source_model_parity`,
`capex_revenue_coverage`); spenders (`hyperscaler_capex`, `neocloud_capex`,
`model_lab_compute_commitments`, `sovereign_ai_spend`) and their funding
cushions (`hyperscaler_free_cash_flow`, `cloud_core_business_cash_flow`);
financing (`ai_infra_debt_issuance`, `private_credit_datacenter_lending`,
`gpu_backed_lending`, `special_purpose_vehicle_financing`,
`vendor_financing`, `circular_ai_financing`, `counterparty_creditworthiness`,
`datacenter_lease_obligations`, `capex_announcement_reflexivity`);
physical supply chain (`nvidia_datacenter_revenue`, `ai_accelerator_supply`,
`custom_silicon_share`, `cowos_advanced_packaging`, `hbm_supply` (with a
memory cluster: `hbm_demand`, `hbm_content_per_accelerator`, `hbm_price`,
`hbm_wafer_tradeoff`, `dram_contract_price`, `industry_memory_capex`,
`memory_cycle_duration`, shared ids with the Micron graph),
`leading_edge_foundry_capacity`, `networking_optics_supply`,
`hardware_refresh_cadence`, `datacenter_construction_capacity`); power
(`datacenter_power_demand`, `grid_interconnection_queue`,
`power_generation_additions`, `electricity_price_inflation`,
`power_purchase_agreements`, `electrical_equipment_lead_times`,
`energy_efficiency_pue`); unit economics (`gpu_useful_life_assumption`,
`gpu_rental_price`, `datacenter_utilization_rate`,
`ai_infra_return_on_capital`, `depreciation_earnings_drag`,
`compute_cost_per_useful_output`). Imports `fed_funds_rate` /
`us_treasury_yields` (from `us-macro-domain.json` and
`us-rates-fiscal-domain.json`) as `external_plug`, and
reuses `us-macro-domain.json`'s `ai_borrowing` node id directly (adds the
micro debt-issuance drivers underneath the macro aggregate, so
`merge_graphs.py` unions both files' edges onto it). Adds two
domain-specific relations, `justifies` (the revenue / return stream that
must materialise for the spend to be rational; a shortfall is the bubble
signal) and `crowds_out` (consumption of a shared constrained resource —
grid power, wafer starts, electrical equipment, capital). 65 nodes / 136
edges; validates clean standalone and merged with `us-macro-domain.json`.
2026-09-25: `ai_end_user_revenue` split into two native sub-components,
`consumer_ai_revenue` and `enterprise_ai_revenue` (`determines`-sum back
into it), plus `consumer_ai_promotional_discounting` (`lowers
consumer_ai_revenue`) capturing the free-tier/discount race among Google,
OpenAI, Anthropic and Meta as of Sep 2026 -- imported into
`ai-capex-bubble-domain.json` as `external_plug` with mirrored local
edges for that graph's own factor-graph inference (see below).
2026-09-28: imports `ai_agent_safety_incident` from
`ai-capex-bubble-domain.json` as `external_plug`, with `lowers
frontier_training_compute` (low confidence). This is the fast path, a lab
pausing its own runs after a containment escape (OpenAI, disclosed 09-26). The
owner graph's regulation path works over months.
2026-09-29: imports `ai_power_supply_adequacy` and `time_to_power_gap` from
`ai-energy-supply-domain.json` as `external_plug`, with mirrored local edges
into `datacenter_utilization_rate` and `ai_capex_digestion_risk`, so the
seven-node power lens here now has an expanded owner graph behind it.
`../stock_knowledge_graphs/oracle-growth-prospects-domain.json` plugs
into it (imports `ai_capex_cycle_trajectory` / `ai_capex_bubble_risk` /
`circular_ai_financing` as `external_plug`, reuses `ai_compute_demand` /
`gpu_useful_life_assumption` by id) — the first company graph to consume
this theme graph. It also imports `ai_bubble_verdict` from
`ai-capex-bubble-domain.json` as `external_plug`, signalling
`ai_capex_bubble_risk` (mirrors that graph's own edge).
2026-10-06: adds the native node `vendor_capital_return` (category
`cash_flow`) — the share of an accelerator or cloud vendor's own free cash
flow committed to its own shares rather than to capacity or to
`vendor_financing` of its customers. It is the missing half of the vendor's
balance sheet: Nvidia's $235B outstanding repurchase authorisation
(2026-09-28, primary) runs out of the same cash flow as the ~$205B of
customer-side support it is extending. `nvidia_datacenter_revenue` `funds`
it; it `diverts` (-) from `vendor_financing` and `signals` (±) into
`capex_announcement_reflexivity` (a buyback is the opposite allocation to an
announced capex plan, and reads either way). This adds the shared relation
`diverts` to the file. `ai-capex-bubble-domain.json` imports it as an
`external_plug` with one edge, `cushions` (+) into
`ai_equity_multiple_premium` — a price-insensitive standing bid under the
complex's largest weight, deliberately *not* wired to lower
`bubble_fragility`, since a discretionary buyback is withdrawable exactly
when it would be needed.
2026-10-06: also imports `us_financial_conditions` from
`us-macro-domain.json` as an `external_plug`, `pressures` (-)
`ai_investor_sentiment`. It had been carried in `watch_next` under an ad-hoc
`us-macro:us_financial_conditions` key — a plug reference written inline,
which `--plug-status` could not see and which broke the every-`net_read`-key-
is-a-node-id rule. Only the sentiment channel is wired: the composite's own
inputs include Treasury yields and credit spreads, both of which this graph
already carries (`us_treasury_yields` as a plug, `corporate_credit_spreads_ai`
natively), so an edge into the financing lens would double-count them.
77 nodes / 154 edges as of this amendment. Otherwise reference material only.

## ai-energy-supply-domain.json

A **thematic standalone graph** on the same schema, expanding the seven-node power lens of `ai-capex-cycle-domain.json` into its own map, with a living `watch_next` (regime / net_read nodes+events / would_ease / would_tighten / would_flip_to_stranded_assets / flags). Terminal node `ai_power_supply_adequacy`; measurable near-term read `time_to_power_gap` (finished shells waiting for power), which feeds `ai_capex_digestion_risk` in the cycle graph. Five lenses: load (`ai_firm_load_requirement`, `datacenter_load_flexibility`, `load_forecast_inflation`, `large_load_tariff_rules`); firm generation (`gas_turbine_backlog`, `btm_gas_generation`, `bridge_power_equipment`, `fuel_cell_onsite_power`, `nuclear_ppas`, `nuclear_uprates_restarts`, `smr_deployment`); renewables, storage and policy; grid (`transmission_buildout`, `transformer_switchgear_supply`, `interconnection_reform`, `permitting_timelines`, `firm_capacity_reserve_margin`); and price / political / market read-through (`capacity_market_price`, `ratepayer_backlash_risk`, `ipp_contracted_earnings`, `power_equipment_oem_orders`, `power_equity_ai_beta`, `stranded_power_asset_risk`). Imports 14 ids from `ai-capex-cycle-domain.json` and 3 from `us-macro-domain.json` as `external_plug`. Uses only the shared relations `raises` / `lowers` / `constrains` / `crowds_out`. 57 nodes / 93 edges, created 2026-09-29; validates clean merged with both owner graphs and with every graph under `ontology/` and `stock_knowledge_graphs/`. US-only; figures come from press and third-party trackers, not filings. Reference material only. First `watch_next` refresh 2026-10-06 (nodes/edges unchanged): regime still scarcity, but the firm-generation *response* has migrated off the turbine queue — GE Vernova is selling 2031 delivery slots, so the late-Sept/early-Oct deal flow went to contracted output from existing nuclear (Amazon/Constellation 690 MW at Calvert Cliffs, Oracle subscribing to 10–20% of Point Beach) and to onsite reciprocating engines instead. Almost none of it is near-term MW, so `time_to_power_gap` does not narrow; `ai_power_supply_adequacy` and `time_to_power_gap` now carry their first dated reads, which is what the cycle graph's power lens cites.

## us-frontier-ai-labs-domain.json

A **comparative standalone graph** on the same schema, with a living
`watch_next` (regime / net_read nodes+events / would_shift / flags).
Terminal node `us_frontier_lab_landscape`, composed from five per-lab
outcome nodes (`openai_competitive_position`,
`anthropic_competitive_position`, `google_ai_competitive_position`,
`meta_ai_competitive_position`, `xai_competitive_position`), each with its own lens of
distribution, revenue, compute-sourcing and funding nodes. The organising
axis is `lab_funding_model_split`: self-funded (Google and Meta, whose
AI capex is paid from ad cash flow via `cloud_core_business_cash_flow`)
versus parent-funded (xAI, owned by SpaceX since Feb 2026) versus externally funded (OpenAI and Anthropic, whose commitments are paid
from `equity_issuance_ai`). Shared nodes are `frontier_capability_parity`,
`frontier_talent_competition` and `lab_safety_reputation`. Imports 12 ids
from `ai-capex-cycle-domain.json` and 6 from `ai-capex-bubble-domain.json`
as `external_plug`, and feeds back into them through
`model_lab_compute_commitments`, `hyperscaler_capex`, `custom_silicon_share`
and `lab_revenue_growth`. 56 nodes / 77 edges, created 2026-09-28 (xAI added the same day);
validates clean merged with both AI-capex graphs.
2026-12-20: the Anthropic nodes read as post-IPO (ANT, listed 2026-11-19), with
figures from the 424B4; `anthropic-growth-prospects-domain.json` owns the detail.
The other four labs still carry September-October 2026 figures.

## ai-capex-bubble-domain.json

A **diagnostic companion** to `ai-capex-cycle-domain.json` on the same
schema, with a living `watch_next` section (regime / net_read nodes+events /
would_confirm_bubble / would_refute / flags). It decomposes the parent's
`ai_capex_bubble_risk` into testable indicators. Terminal node
`ai_bubble_verdict`, fed by `bubble_fragility`; `disorderly_repricing`
needs a `bubble_trigger_event` (`collapses_to`) with fragility as the
`amplifies` term, so a fragile base with no trigger reads as a bubble, not
a burst. Five lenses: justification (`ai_revenue_to_capex_ratio`,
`commitment_to_revenue_ratio`, `lab_revenue_growth`), funding
(`capex_to_operating_cash_flow`, `external_funding_share_of_capex`,
`true_ai_leverage`), circularity (`round_trip_revenue_share`,
`top_counterparty_backlog_share`), asset economics (`depreciation_life_gap`,
`roic_minus_cost_of_capital`) and valuation (`shiller_cape`,
`excess_cape_yield`, `ai_equity_multiple_premium`, calibrated by
`dotcom_1999_benchmark`; 2026-11-21 added `ai_equity_drawdown`, the realised
price fall, which `lowers` the premium and AI sentiment but `raises`
`corporate_credit_spreads_ai`: a fall cuts fragility through the multiple and
tightens funding through credit, so read it beside the P/E), and a sixth lens for Chinese open-weight
disruption (`open_source_model_parity` -> `open_weight_price_gap` ->
`us_lab_pricing_power` / `us_lab_price_war` -> `lab_revenue_growth`, offset
by `jevons_demand_response` and `enterprise_onprem_ai_capex`, with
`china_compute_decoupling`, `chinese_model_usage_restrictions`,
`frontier_guardrail_restrictions`, `ai_agent_safety_incident` and
`frontier_agent_regulation_risk` -- the July 2026 OpenAI-agents /
Hugging Face incident, where hosted-API guardrails pushed the defender to
self-host GLM-5.2). 2026-10-08: imports `time_to_power_gap` and
`nuclear_ppas` from `ai-energy-supply-domain.json` as `external_plug` (long-lead
power spend that earns nothing until energised; edges into
`capex_revenue_coverage` and `external_funding_share_of_capex`). Imports 34 ids from `ai-capex-cycle-domain.json`,
11 company-level ids from
`../stock_knowledge_graphs/accounting-fundamentals-domain.json`
(`free_cash_flow`, `operating_cash_flow`, `interest_coverage_ratio`,
`impairment_risk`, `related_party_transactions`, …) and `fed_funds_rate` /
`us_treasury_yields` (from `us-macro-domain.json` and
`us-rates-fiscal-domain.json`) as `external_plug`. Added
`us_consumer_spending` from `us-activity-domain.json` (2026-09-25, the
mortgage-rate channel: `us_treasury_yields lowers us_consumer_spending`
raises `ai_end_user_revenue` low-confidence -- consumer AI products like
Meta's Muse paid agent draw on discretionary household spending, not just
enterprise/API budgets, but the consumer-vs-enterprise split of
`ai_end_user_revenue` isn't separately tracked).
84 nodes / 111 edges; validates clean merged with all three owner graphs
plus `us-macro-domain.json`. Signal nodes carry `proxy` / `bubble_if`
attributes (heuristic thresholds, not backtested). Reference material
only. 2026-09-25: `ai_end_user_revenue` split into `consumer_ai_revenue`
/ `enterprise_ai_revenue` in the owner graph (`ai-capex-cycle-domain.json`,
both imported here as `external_plug`, `determines`-summing back into
`ai_end_user_revenue`); added `consumer_ai_promotional_discounting`
(`lowers consumer_ai_revenue`) -- as of Sep 2026 all four major consumer
AI providers (Google, OpenAI, Anthropic, Meta) are discounting or
free-tiering rather than holding headline price, a bubble-consistent
signal on the justification leg. 2026-10-06: imports `vendor_capital_return`
from `ai-capex-cycle-domain.json` as an `external_plug`, `cushions` (+)
`ai_equity_multiple_premium` — the vendor's own repurchase authorisation as
an announced, price-insensitive bid under the complex's largest weight. It
is not wired to lower `bubble_fragility`: a discretionary buyback is
withdrawable precisely in the tape that would need it. 86 nodes / 118 edges
as of this amendment. 2026-10-15: CDS added as native nodes so the funding
leg reads the *nature* of the bubble, not only its level --
`ai_counterparty_cds` (Oracle / CoreWeave 5y, the levered offtaker tier;
`signals -` `counterparty_creditworthiness`, `raises`
`financing_deal_failure`) and `hyperscaler_cds_basket` (AMZN / GOOGL /
MSFT / META) both feed `ai_credit_stress_breadth`: stress contained to the
counterparty tier points to `orderly_digestion`, stress that reaches the
basket `amplifies` `disorderly_repricing`. `circular_ai_financing` and
`top_counterparty_backlog_share` `expose` breadth, as the paths a
counterparty default would take into the basket. 93 nodes / 138 edges.

## ai-decision-models-domain.json

Decision models ("System One" / classification models: TypeSafe Jev, Laya, the
OpenAI Decisions API, Cloudflare Clef) and whether cheaper single-pass
decisions shrink or grow demand for accelerators and HBM. Terminal
`decision_model_compute_impact`. Main channel is complement, not
substitution (`frontier_model_complementarity`): decision models route,
gate and escalate to frontier models; substitution is limited to trivial calls. Plugs 6 ids from
`ai-capex-cycle-domain.json` (`jevons_demand_response`, `hbm_supply`,
`custom_silicon_share`, ...) and 2 from `ai-capex-bubble-domain.json`
(`us_lab_price_war`, `lab_revenue_growth`). Living `watch_next` (created
2026-10-05; all figures vendor-reported).

## upi-mdr-policy-domain.json

Another **standalone graph** on the same schema, with `live` (dated
snapshot) and `watch_next` sections like
`nri-deposit-reserve-route-domain.json`. Central node `mdr_policy` — the
current UPI/RuPay-debit MDR pricing regime. Maps why zero-MDR (2020
Finance Act mandate) gave way to the September 2026 Gazette
notification's tiered MDR (free below Rs 2,000, 0.4% on P2M Rs
2,000-75,000 capped above, effective 2026-10-15, confirmed permanent by
government officials 2026-09-16 after 2026-09-15 coverage read it as
ambiguous above the threshold) — the fiscal-burden case
(`upi_operating_cost`, `fiscal_burden_zero_mdr`, the Standing Committee
on Finance), the revenue-split mechanism (`mdr_revenue_split` → issuer
bank / PSP-app provider / acquiring bank economics), and the live
durability risks (`political_opposition` 'UPI tax' framing,
`supreme_court_pil`, `merchant_trader_opposition`) against the
`market_reaction_reversal` that flipped Paytm from -4.3% (15 Sept,
pricing the ambiguity) to +7% (16 Sept, once confirmed permanent). First
graph in this repo to be the declared **native owner** of an id another
graph previously defined locally:
`../stock_knowledge_graphs/paytm-fintech-growth-prospects-domain.json`'s `mdr_policy`
node was retrofit to an `external_plug` pointing here, per the
ownership-precedence rule below ("an `ontology/` graph first ... then a
sector graph"). Reference material only.

## index-inflows-domain.json

Another **standalone graph** on the same schema, with a living
`watch_next` section (regime / net_read / gaps / sources). Two outcome
nodes: `cap_tier_inflow_leadership` (large / mid / small) and
`sector_inflow_leadership` (10 sector-index inflow nodes: financials, IT,
auto, FMCG/consumption, pharma/healthcare, metal, realty, energy,
infra/capex, PSU). Capital sources (`mf_sip_flows`, `mf_lumpsum_flows`,
`retail_direct_flows`, `passive_index_flows`, `epfo_etf_flows`, plus
`fii_equity_flows` / `domestic_dii_flows`) are routed by
`benchmark_mapping`, `flexi_multicap_tier_allocation`, `sip_scheme_mix`,
`fii_sector_tilt` and `amfi_mcap_reclassification`; the split is set by
`relative_index_performance`, `relative_tier_valuation`,
`retail_risk_appetite`, `redemption_pressure` and `fund_house_inflow_caps`.
Three measurement nodes (`amfi_category_net_flows`,
`nsdl_sector_fpi_flows`, `etf_creation_data`) name the series to pull.
No source publishes inflow per index, so tier and sector inflow nodes are
inferred; `meta.how_to_read.caveat` says why active category flow alone
understates large caps. Imports `fii_equity_flows`, `domestic_dii_flows`,
`india_equity_valuation`, `india_earnings_growth` from
`fii-flows-domain.json` as `external_plug`, and `sif_flows` from
`sif-domain.json`. Reference material only.

## sif-domain.json

A **standalone graph** with a living `watch_next` section (regime /
net_read / gaps / sources), split out of `index-inflows-domain.json` when
the SIF material outgrew it. Terminal node `sif_flows` (money into SEBI's
Specialised Investment Funds). Drivers: `long_only_return_drag` and
`nfo_supply` (raise), `sebi_category_rules` (gates), `sif_scheme_leadership`
(raises; corroborated by `sif_vs_multi_asset_fund`, same-date NAV change of
a SIF against a long-only multi-asset fund), with
`sif_tax_classification_risk` dampening and `sif_redemption_liquidity`
constraining. Imports `long_only_return_drag`, `nfo_supply` and
`sebi_category_rules` from `index-inflows-domain.json` as `external_plug`,
which in turn imports `sif_flows` and keeps its edges into the cap-tier
and lump-sum nodes. Scheme figures are months old and partly from
distributor pages; `watch_next.gaps` lists what is unreconciled.

## capital-outflow-destination-domain.json

A **standalone graph** with a living `watch_next` section (regime /
net_read / gaps / sources). It is the destination-side counterpart to
`fii-flows-domain.json`: terminal node `outflow_destination_mix` splits
capital leaving Indian equity into `usd_cash_parking`, `us_duration_bid`,
`energy_commodity_allocation`, `em_peer_rotation`, `fpi_india_debt_flows`
and `usd_repatriation_demand`. The core local lever is `cash_hurdle_gap`
(`us_cash_yield` minus `expected_usd_return`). It also has a
`precious_metals_liquidation` channel, for when gold and silver are sold
along with equity, and a `domestic_absorption_ratio` node (DII buying
divided by FII selling). It imports as `external_plug` nodes:
`fii_equity_flows`, `domestic_dii_flows`, `china_allocation_shift`,
`ai_trade_rotation`, `expected_usd_return` and
`india_current_account_deficit` from `fii-flows-domain.json`; the
rate, dollar, gold, crude, INR, geopolitical-risk and risk-sentiment nodes
from `us-macro-domain.json`; `dash_for_cash`, `forced_deleveraging` and
`dollar_tightening_regime` from `equity-drawdown-classifier-domain.json`;
`forex_reserves_management` from `india-macro-domain.json`; and
`retail_risk_appetite` from `index-inflows-domain.json`. Three signal
nodes (`us_mmf_assets`, `epfr_country_flows`, `nsdl_fpi_split`) name the
series to pull. Reference material only.

## india-stock-fno-domain.json

A **reference standalone graph** on the same schema (no living `watch_next`; it is concept structure, not a dated read). Explains how stock futures and options on an NSE-listed stock are built, priced and read. Terminal node `derivatives_positioning_read`. Four layers (listed in `meta.how_to_read`): contract (`stock_futures`, `stock_options`, `lot_size`, `expiry_date`), pricing (premium = `intrinsic_value` + `time_value`, `implied_volatility`, the four Greeks, `futures_basis` / `cost_of_carry`), positioning (`open_interest`, the four-state `oi_price_matrix`, `rollover`, `put_call_ratio`, `call_oi_wall` / `put_oi_floor`, `max_pain`) and mechanics (`physical_settlement`, `margin_requirement`, `mwpl_ban_period`, `delta_hedging`). Key caution node: `expiry_oi_distortion` -- near-month OI falls at expiry from settlement, square-offs and rollover alone, so an OI drop then is not short covering until next-month OI is checked; likewise `short_positions` includes hedges and cash-futures arbitrage legs, not only bearish bets. Reuses `implied_volatility`, `put_call_ratio` and `delivery_percentage` ids from the company graphs (category `positioning`). 62 nodes / 107 edges, created 2026-09-29; validates clean merged with every graph under `ontology/` and `stock_knowledge_graphs/`. India-specific facts (Tuesday monthly expiry, physical settlement, 95% MWPL ban trigger) are as of Sep 2026 and should be re-checked against NSE circulars. Reference material only.

## boring-steady-compounders-domain.json

A **standalone theme graph** on the same schema, with a small living `watch_next` (trailing returns and holdings snapshot). Maps what makes a large US business "boring and steady" (moat types → `moat_durability` → `pricing_power` → margin / ROCE → `earnings_compounding` → `eps_growth`), what the market pays for it (`quality_premium`, `cost_of_capital`, `quality_factor_crowding` → `valuation_multiple`, with `multiple_compression` and `growth_rally_lag` as the drags), eight cohort nodes with example tickers (payments networks, ratings/exchanges/data, enterprise software, staples/retail, healthcare, industrial toll-roads, utilities, insurance brokers), the funds that package it (`vig_etf`, `moat_etf`, `schd_etf`, `qual_etf`, `nobl_etf`, with screen, weighting, expense-ratio and overlap nodes) and the Indian-resident frictions (`lrs_limit`, `tcs_on_remittance`, `us_dividend_withholding`, `india_foreign_asset_tax`, `us_estate_tax_exposure`, `inr_strength`). Terminal nodes `steady_compounder_total_return` (USD) and `inr_net_investor_return`. Imports nine accounting ids from `accounting-fundamentals-domain.json`, and `us_treasury_yields`, `global_risk_sentiment` and `inr_strength` from `us-macro-domain.json`, as `external_plug`. 66 nodes / 97 edges, created 2026-09-30 (SCHD holdings, yield and returns added the same day). Tax, TCS and fee figures in node `proxy` fields are as of writing and need re-checking. Reference material only.

## cross-graph-backbone-domain.json

A **standalone meta graph** on the same schema (no `watch_next`) whose purpose is one graph that gives a quick idea of all the others. It picks three nodes from each of the 91 `ontology/` and `stock_knowledge_graphs/` graphs (273 nodes) and links them across graphs (394 edges, rebuilt 2026-12-10 by `scripts/build_backbone.py`). Node pick per graph: the terminal outcome, the native node that reaches the most other graphs, and the most-connected native node, skipping ids that several company graphs define separately. Every node is an `external_plug` naming its owner file. Edges carry an `origin`: `derived` (251; a 1-3 hop path that already exists in the source graphs, relation `transmits_to`, mechanism names the path, never routed through ids that several company graphs define separately, because merging fuses those ids across unrelated companies), `curated` (58; hand-authored judgement links, confidence tagged) or `overlap` (85; each graph links to its two most-overlapping peers by shared node-id count, relation `shares_drivers_with`, low confidence, no causal claim). Sparsity rule: any two graphs are linked by at most 3 edges. Every graph is reachable from every other except `market-signals-dashboard-domain.json`, which has no link (two components); 43 nodes carry no link, kept because they are one of a graph's three picks. Twelve curated links are unused because an endpoint is not in the current pick; they stay in `scripts/backbone_curated_edges.json` and return if the pick changes. Read it with `uv run python scripts/graph_explore.py backbone <node id | graph name | label>` (add `--depth 2` for a second causal hop, `--why` for each edge's mechanism), which lists the graphs to open and separates causal links from overlap-only ones; `graph_explore.py` leaves the backbone out of its default file set because its shortcut and overlap edges would corrupt `paths` / `blast` / `neighbors`. Reference material only.

## risk-regime-tier-allocation-domain.json

A **standalone graph** on the same schema, with a living `watch_next` (regime / net_read nodes / verdict / would_confirm / flags). Terminal node `lowest_risk_tier`, ranked from four downside-risk nodes (`large_cap_downside_risk`, `mid_cap_downside_risk`, `small_cap_downside_risk`, `commodity_downside_risk`, the last built from gold, crude and industrial-metal legs). Each equity tier has its own price position, valuation stretch, breadth and `*_sentiment_extreme` (capitulated to euphoric). `forced_selling_pressure` and `selling_exhaustion` keep a cheap-but-still-falling tier apart from one that has stopped; `tier_divergence` and `small_cap_liquidity_gap` carry the small-cap catch-down risk. A behavioral layer (`herding_behavior`, `fomo_chasing`, `extrapolative_expectations`, `lottery_preference`, `anchoring_to_prior_peak`, `dip_buying_reflex`, `disposition_effect`, `sip_habit_mental_accounting`, `narrative_contagion`, summed in `behavioral_bias_load`) explains overshoot and late capitulation; those nodes have no series and are read from flows. Macro enters through `discount_rate_pressure`, domestic flow support, the dollar, real yields and oil. A sector-by-tier layer (second terminal `best_sector_tier_route`; eight `sector_*_leadership` nodes, `tier_sector_weight_mismatch`, `large_cap_index_concentration`, `large_cap_return_drag`, `sector_dispersion`, plus a native pharma/healthcare driver cluster) maps each leading sector to the tier that holds most of it, since the Nifty 50 is 35.6% financials and its leaders (healthcare 4.9% vs 10.2% in Midcap 150) sit elsewhere. A cross-asset crowding and exit-liquidity layer (third terminal `trim_into_liquidity_signal`; extension nodes for US equity, AI hardware, China and precious metals, calibrated to the January 2026 gold/silver top in `peak_analog_jan_2026_precious_metals`; `indian_overseas_fund_demand`, `international_etf_premium_to_nav`, `exit_liquidity_window` and `vehicle_exit_liquidity`, `overseas_investment_cap`, `premium_compression_signal`) reads where consensus is crowded and whether the exit is open. A stock-selection layer (`stock_selection_over_index`, `intra_sector_valuation_gap`, `enterprise_ai_adoption_capability`, `ai_deflation_exposure`, `value_trap_risk`, `premium_paid_risk`) screens stocks inside a capitulated sector, with the Indian IT screen in `watch_next.it_stock_screen` from `../scripts/sector_stock_screen.py`. The price leg comes from `../scripts/crowding_scan.py` (own-5y percentiles of 200dma extension and 6m return). 136 nodes / 234 edges, created 2026-10-03; `external_plug` nodes from `us-macro`, `fii-flows`, `index-inflows`, `capital-outflow-destination`, `equity-drawdown-classifier`, `gold-price`, `ai-capex-bubble`, `india-macro`, `rbi-functions` and `india-sector-earnings-forecast`; validates clean merged with all of them. Tier P/E and breadth reads are weak (aggregator, July-dated or not pulled) and flagged. Ranks risk only, not entry timing. Reference material only.

## risk-cycle-phase-map-domain.json

A **topology graph** on the same schema, with a living `watch_next` of placements. `meta.goal` states the purpose: avoid herd behavior at both ends (euphoria and capitulation) by reading where each asset, tier, sector, stock group and holding vehicle sits in the risk cycle relative to the others. Eight `cycle_phase` nodes (`capitulation`, `washed_out_base`, `early_recovery`, `broad_markup`, `heated`, `euphoric_peak`, `rolling_over`, `markdown`) form a closed loop with `precedes` edges, including skip and reverse paths; seventeen qualitative tells (`everyone_owns_it`, `nobody_asks`, `vehicle_premium_breaks`, `leaders_turn_first`, ...) `classifies` into phases; each phase `dictates_response` to a posture. Nineteen `market_segment` entities `occupies` a phase with a confidence and a direction, and `leads_turn_of` edges say whose turn is the early read on whose (AI hardware for the US index, thin overseas-ETF units for the rest, large caps for mid and small caps). No node carries a number; each entity's `maps_to` names the nodes in `risk-regime-tier-allocation-domain.json` where the supporting numbers live, for drill-down. Adds three relations (`precedes`, `occupies`, `leads_turn_of`) and two categories (`cycle_phase`, `market_segment`) to `taxonomy.json`. 51 nodes / 108 edges, created 2026-10-03; validates clean against every graph under `ontology/` and `stock_knowledge_graphs/`. Placements are judgments from tells, first pass. Reference material only.

## Not yet indexed here

`gold-price-domain.json` and `india-gdp-controversy-domain.json` exist
under this directory but don't have a summary above yet — read their `meta.frame` directly. (`taxonomy.json`
is the shared vocabulary file, not a content graph; see the section on
it below.)

## Cross-graph reuse

Graphs increasingly reuse each other's nodes rather than redefining them —
e.g. `stock_knowledge_graphs/paytm-fintech-growth-prospects-domain.json`'s
`earnings_power` imports `stock_knowledge_graphs/accounting-fundamentals-domain.json`'s
`fundamental_accounting_value` as an external plug node, and
`nri-deposit-reserve-route-domain.json`'s `sterilisation_response` imports
four instrument nodes from `india-macro-domain.json`, and
`ecb-policy-domain.json` imports `fed_funds_rate`, `us_treasury_yields`,
`us_dollar_index`, `crude_oil_price`, `global_risk_sentiment` and
`geopolitical_risk` from `us-macro-domain.json` while feeding back into it
via `eur_usd -> us_dollar_index` (the euro is DXY's largest weight) — a
two-way link, not just one-directional import. `boj-policy-domain.json`
imports `fed_funds_rate`, `us_treasury_yields`, `global_risk_sentiment` and
`crude_oil_price` from `us-macro-domain.json` as `external_plug` nodes, one
of them (`global_risk_sentiment`) wired in with a `gates` edge — a veto
relation, not a push. `gold-price-domain.json`
goes further and reuses `gold_price` itself as a shared node id with
`us-macro-domain.json` — rather than importing it as a plug, it adds new
physical demand/supply and positioning edges (ETF flows, mine/scrap
supply, COMEX positioning, India/China demand) onto the same terminal
node, so `merge_graphs.py` unions both files' edges into one picture.
`ai-capex-cycle-domain.json` does the same trick with `us-macro-domain.json`'s
`ai_borrowing`: it imports `fed_funds_rate` / `us_treasury_yields` as
`external_plug` but reuses `ai_borrowing` as a shared id, adding the micro
debt-issuance drivers (`ai_infra_debt_issuance`, `ai_capex_gdp_contribution`)
underneath the macro aggregate.
`../stock_knowledge_graphs/indian-it-services-sector-signal-domain.json` is the
first *sector* signal graph to import macro plugs: `fed_funds_rate`,
`us_treasury_yields`, `inr_strength`, `global_risk_sentiment` and
`ai_borrowing` from `us-macro-domain.json` plus `fii_equity_flows` from
`fii-flows-domain.json`, wiring the US-rate / dollar / risk-appetite /
AI-capex-financing / foreign-flow channels into its internal
`us_client_budget_uncertainty`, `sector_pe_multiple`, `rupee_depreciation`,
`hyperscaler_ai_capex` and `fii_dii_flows_it` nodes (the internal nodes are
kept; the plugs sit upstream). The
convention: add the node with `category: "external_plug"`, a definition
that starts `External plug (<source>-domain.json).` naming the file that
defines the id natively, and a
`determines`/`calibrates`/`gates` edge into whatever local node needs it.
Each shared concept has one id and one native owner — e.g. the RBI repo
rate is `rbi_policy_rate`, owned by `india-macro-domain.json`; the
current-account deficit is `india_current_account_deficit`, owned by
`fii-flows-domain.json`. Don't coin a local id for a concept another
graph already defines (`dxy` for `us_dollar_index`); import the plug
instead. Country-specific variants of a generic term take a suffix
(`inflation_expectations_jp`, `private_consumption_jp`) so a merge doesn't
fuse two economies into one node.

Use `../scripts/merge_graphs.py` to read graphs together instead of manually
cross-referencing files — `--validate` checks edge/relation integrity
across a set of files, `--trace NODE_ID` shows every edge touching a node
across files, `--path FROM TO` finds the shortest cross-graph edge path,
and `--plug-status FILE` prints an `external_plug` node's owner file's
`watch_next` date plus any text mentioning that node id — read that
before web-searching for a plugged node's current value, since the owner
file has often already done that research, dated, in its own last run.

## Node authoring: definitions stay short, edges carry the knowledge

A node's `definition` is a basic identification — what the term means,
one or two sentences. It is not the place to encode relationships,
mechanisms, or evidence; that knowledge should be visible from the graph
structure itself (an `edge` with a `relation` + `mechanism`), which is
what makes the graph queryable via `../scripts/merge_graphs.py --trace` /
`--path` instead of requiring a human to read prose. If a node needs more
than a definition — a numeric threshold, a data source, a confidence
band, a citation — add it as a new attribute on the node object (the way
`proxy` already works) rather than folding it into `definition`. Existing
nodes with long definitions predate this convention; don't feel obligated
to retrofit them, but new nodes and edits should follow it.

## taxonomy.json: one meaning per relation and category

`taxonomy.json` is the canonical vocabulary for every graph in this
directory and in `../stock_knowledge_graphs/`: one wording per relation (`relation_types`), a defined list of
node categories (`node_categories`), and the edge signs (`+`, `-`, `±`).
A graph's `relation_types` block is the **verbatim subset** of the
taxonomy that its own edges use — copy the lines, don't reword them, and
don't declare relations no edge uses. Every node `category` must be in
`node_categories`; domain lenses (`push_global`, `asset_quality`, …) are
fine, but add a new one to the taxonomy with a definition rather than
coining a synonym for an existing one. A node id defined natively in more
than one graph carries the same category everywhere.

If a new edge doesn't fit an existing relation's meaning, add a new
relation to the taxonomy rather than stretching one — `gates` is an
enabling precondition or veto, and a hard capacity ceiling is
`constrains`, not `gates`.

A shared id's category comes from the graph that defines it: an
`ontology/` graph first, then
`../stock_knowledge_graphs/accounting-fundamentals-domain.json`, then a
sector graph. A company graph reusing the id adopts that category.

`../scripts/merge_graphs.py --validate` enforces all of this for every
input graph file, alongside the edge / relation integrity checks.

## india-sector-earnings-forecast-domain.json

A **standalone graph** on the same schema, with a living `watch_next`,
terminal node `q2fy27_nifty_earnings_growth`. Forecasts Q2 FY27
(Jul-Sep 2026) sector earnings from the Q1 FY27 base (`q1_earnings_base`,
`earnings_revision_momentum`) through the quarter's two shocks. Oil runs
through `diesel_crack_spread` / `gross_refining_margin` /
`omc_marketing_margin` / `windfall_tax_risk` (beneficiaries) and
`petchem_feedstock_cost` / `energy_fuel_cost` / `freight_logistics_cost` /
`aviation_turbine_fuel` (squeezed sectors). The monsoon acts with a lag
through `kharif_output` → `rural_wage_income` → rural demand, food
inflation and `unsecured_microfinance_stress`. Gold runs through `domestic_gold_price_inr` and the old-gold-exchange margin squeeze into `sector_gold_jewellery`. Sixteen `sector_*` nodes
feed the outcome. Imports `crude_oil_price`, `inr_strength`,
`monsoon_rainfall`, `rural_demand`, `urban_demand`, `food_inflation`,
`bank_credit_growth`, `government_capex`, `rbi_policy_rate`,
`net_interest_margin` and `input_cost_inflation` as `external_plug`.

## french-bond-crisis-domain.json

A **standalone graph** with a living `watch_next`, terminal node
`french_bond_stress` (the OAT-Bund premium). Maps the fiscal snowball
(deficit → debt → interest burden vs nominal growth), hung-parliament and
2027-election risk, OAT supply/foreign demand, ratings, and the ECB backstop
gated by `tpi_eligibility` (blocked while France sits in the EDP). Plugs
`bund_yield`, `periphery_sovereign_spread`, `fragmentation_risk`,
`transmission_protection_instrument`, `ecb_deposit_facility_rate`, `eur_usd`
from `ecb-policy-domain.json` and `global_risk_sentiment` from
`fii-flows-domain.json`. Created 2026-10-05.

## gold-price-action-domain.json

A **standalone graph** on the same schema, with a living `watch_next` (in the
SQLite store, not the JSON). Reads the *path* of `gold_price` rather than its
long-run drivers, which stay in `gold-price-domain.json` and
`us-macro-domain.json`: spot against its 50/200 averages and the $4,000 level
(`gold_trend_position`, `gold_death_cross`, `gold_round_number_support`,
`gold_drawdown_from_high`), what is selling it (`rates_driven_selloff` vs
`deleveraging_selloff` vs a failed `safe_haven_bid`, classified in
`gold_selloff_driver_regime`), how much positioning is left to unwind
(`speculative_net_long_unwind`, `speculative_crowding_residual` from the CFTC
COMEX non-commercial net long, `gold_etf_holding_overhang`), and whether
`structural_floor_demand` and a `gold_stabilisation_signal` have appeared.
Terminal node `gold_trend_state`. 29 nodes / 40 edges, created 2026-10-31;
`external_plug` nodes from `us-macro`, `fed-rate-hike-signal`, `gold-price`
and `equity-drawdown-classifier`. First run (2026-10-31): rates-driven
downtrend, $4,000 broken 10-30, net long still about +186k (56% of OI).
Prices are aggregator closes and the COT is as of Tuesday; both flagged.
Reference material only.

## silver-price-action-domain.json

A **standalone graph** with a living `watch_next`, refreshed by
`/silver-price-action`. Reads silver's path through a `monetary_leg` (gold,
real yield, dollar) and an `industrial_leg` (solar, electronics,
manufacturing), plus supply, market balance, inventories, positioning and
cross-asset links. Terminal node `silver_downside_state`; `external_plug`
nodes from `us-macro`, `capital-outflow-destination`, `gold-price-action`,
`fed-rate-hike-signal` and `equity-drawdown-classifier`. Created 2026-12-05.
Reference material only.

## us-midterm-gold-ai-domain.json

A **standalone graph** on the same schema, with a living `watch_next` (in the
SQLite store). Reads a Democratic Congress, and the Iran war, into gold and
the AI cycle. Central node `ai_gold_link_regime`, terminal node
`midterm_gold_ai_state`; see the graph's own `meta.frame` and
`meta.how_to_read`. 41 nodes / 58 edges, created 2026-11-04. Reference only.

## private-credit-stress-domain.json

A **diagnostic graph** with a living `watch_next` (regime / net_read nodes+events / would_escalate_to_systemic / would_ease_to_contained / flags), driven by `/private-credit-analysis`. Terminal node `private_credit_verdict` (contained / sector stress / systemic), fed by `stress_fragility` and `systemic_spillover`; `systemic_spillover` needs a `private_credit_trigger_event` (`collapses_to`) with fragility as the `amplifies` term, so a fragile base with no trigger reads as sector stress, not a crisis. Five lenses: liquidity (`bdc_redemption_requests`, `redemption_gating`, `bdc_discount_to_nav`, `private_mark_opacity`, `fund_liquidity_buffer`, `semi_liquid_fund_inflows`), credit quality (`private_credit_default_rate`, `nonaccrual_rate`, `pik_income_share`, `software_borrower_exposure`, `recovery_rate`, `amend_and_extend_share`, `small_borrower_default_rate`, `bdc_dividend_coverage`), AI-datacenter exposure (`ai_datacenter_credit_concentration`, `datacenter_bond_spreads`, `neocloud_refinancing_risk`, `ai_project_loan_discount`, `ai_tenant_payment_deferral`), transmission (`bank_lending_to_private_credit`, `insurer_private_credit_holdings`, `fund_leverage`, `insurer_rating_pressure`) and the rate/credit macro. `gfc_2008_benchmark` calibrates the 2008 comparison. Imports 11 ids as `external_plug` from `ai-capex-cycle-domain.json`, `ai-capex-bubble-domain.json`, `us-macro-domain.json`, `us-rates-fiscal-domain.json` and `us-labor-domain.json`. `meta.how_to_read.early_warnings` pairs each trigger with the step before it; a 5% pro-rata cap is `redemption_gating`, not `fund_gate_cascade`. 44 nodes / 63 edges, created 2026-12-19; validates clean merged with its owners. Reference material only.
