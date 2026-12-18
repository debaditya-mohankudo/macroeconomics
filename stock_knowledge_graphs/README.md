# stock_knowledge_graphs/

Per-company value graphs and sector-level signal maps, all on the same
`meta` / `relation_types` / `nodes` / `edges` schema as `../ontology/`.
Two shapes:

- **Company graphs** (e.g. `paytm-fintech-growth-prospects-domain.json`,
  `hdfc-bank-growth-sentiment-domain.json`, `icici-bank-growth-prospects-domain.json`,
  `apple-growth-prospects-domain.json`, `lululemon-growth-prospects-domain.json`,
  `victorias-secret-growth-prospects-domain.json`, `happiest-minds-growth-prospects-domain.json`,
  `tcs-growth-prospects-domain.json`, `infosys-growth-prospects-domain.json`, `deepak-nitrite-growth-prospects-domain.json`,
  `anupam-rasayan-growth-prospects-domain.json`, `tata-chemicals-growth-prospects-domain.json`,
  `tata-motors-cv-growth-prospects-domain.json`, `tata-motors-pv-jlr-growth-prospects-domain.json`,
  `boschltd-growth-prospects-domain.json`, `thangamayil-jewellery-growth-prospects-domain.json`,
  `railtel-growth-prospects-domain.json`, `hindustan-copper-growth-prospects-domain.json`,
  `oracle-growth-prospects-domain.json`, `finolex-cables-growth-prospects-domain.json`,
  `siemens-energy-india-growth-prospects-domain.json`, `nvidia-growth-prospects-domain.json`,
  `amd-growth-prospects-domain.json`, `broadcom-growth-prospects-domain.json`, `micron-growth-prospects-domain.json`,
  `fico-growth-prospects-domain.json`, `microsoft-growth-prospects-domain.json`,
  `ltts-growth-prospects-domain.json`, `coreweave-growth-prospects-domain.json`,
  `mcx-growth-prospects-domain.json`)
  -- one company's terminal stock-value/prospect node, its own mechanics.
- **Sector graphs** (`indian-banking-`, `indian-nbfc-`, `indian-fmcg-`,
  `indian-realty-`, `indian-metal-`, `indian-it-services-`,
  `indian-auto-ancillary-`, `indian-chemical-`, `indian-gold-jewellery-sector-signal-domain.json`)
  -- a terminal `..._sector_prospect` node split as earnings-growth-side x
  valuation-multiple-side, net of consensus/crowding risk, with a living
  `watch_next` section (dated rows in the watch_next SQLite store, not the JSON; no commit per run).
  Each sector graph derives its own node/edge topology fresh from that
  sector's actual regime rather than copying the last sector's shape --
  only the outer schema and the five-lens `how_to_read` convention
  (growth / tailwind / overhang / overheat / consensus-dangerous) repeat.
- **Base graph** (`accounting-fundamentals-domain.json`) -- one
  company-agnostic map of earnings-quality / cash-conversion / forensic
  accounting terms, terminal node `fundamental_accounting_value`, that the
  company graphs specialise: they import it as an `external_plug` into
  `earnings_power` or reuse its ids (`debt_to_equity`,
  `operating_cash_flow`, `return_on_capital_employed`, `buyback_activity`,
  ...) verbatim for cross-graph `merge_graphs.py --trace` comparison.
  Moved here from `../ontology/` because feeding these graphs is its whole
  purpose.

None of these files are consumed by the codebase; they're reference
material, each tracked in git with its own commit per update.

See each file's `meta.frame` for the primary source of truth on what it
covers; the per-file sections below are the maintained index for the
files with enough distinctive structure to be worth summarising here.
`CLAUDE.md` (repo root) points here instead of repeating these summaries
-- same convention as `../ontology/README.md`.

The Obsidian vault mirrors this index as domain hubs: `Market/INDEX.md` in the vault, one note per graph domain. Check them against this directory with `uv run python scripts/vault_hubs.py` (reports missing graph paths, unmentioned graphs, unresolved links, unlinked trackers).

## accounting-fundamentals-domain.json

The **generic base graph the per-company graphs specialise** — a
company-agnostic map of earnings quality, cash conversion and forensic
accounting terms, terminal node `fundamental_accounting_value`. It lives
here (moved out of `../ontology/`, which is now only macro / sector
reference graphs) because its whole purpose is to feed the company
graphs: they either import `fundamental_accounting_value` as an
`external_plug` into their `earnings_power` node, or reuse individual ids
(`debt_to_equity`, `operating_cash_flow`, `return_on_capital_employed`,
`buyback_activity`, …) verbatim for cross-graph `merge_graphs.py --trace`
comparison. Same rules as the rest: nothing in the codebase consumes it;
tracked in git, an update needs its own commit.

**When this graph defines an id, its category is the authoritative one.**
A company graph reusing the id adopts that category (or declares the node
`external_plug` citing this file, which keeps the company-specific
`definition` and `label` while deferring ownership) -- `merge_graphs.py
--validate` rejects two native declarations of one id with different
categories. Note the base graph's own convention when picking: every
income-statement line here is `earnings`, including the charges
(`interest_expense`, `other_income`, `exceptional_items`, `tax_rate`), and
`cost` is not used in this file at all.

**A split id is the failure mode `--validate` cannot see.** It compares
categories only across graphs declaring the *same* id, so one concept
living under two ids passes silently while `--trace` quietly returns half
the picture. The consolidated top line was split `revenue` / `total_revenue`
across nine graphs this way until 2026-10-01. Before adding a node, check
the base graph and `scripts/find_similar_terms.py` for the concept under
another name; reuse the existing id and keep the company's own wording in
`label` / `definition`.

## paytm-fintech-growth-prospects-domain.json

A **standalone graph** on the same schema as the `../ontology/` graphs,
with a living `watch_next` section. It maps the financial terms, KPIs and
sentiment parameters that set the value of a payments-plus-lending
platform stock like **Paytm (One97 Communications)**, with
`paytm_stock_value` as the terminal node. Fundamental value =
`earnings_power` × `valuation_multiple`: one arm runs company growth
(`gmv`/TPV, `mtu`, `merchant_base`, `device_deployments` → the four segment
revenues → `operating_revenue` / `revenue_growth`) through unit economics
(`take_rate`, `net_payment_margin`, `contribution_margin`, `ltv_cac_ratio`,
`fldg_share`) and `operating_leverage` into `ebitda_margin` → `adjusted_ebitda`
→ `pat` → `earnings_power`, with `esop_cost` and `credit_cost` as the
drains; the other arm is sentiment / positioning (`analyst_consensus`,
`earnings_surprise`, `guidance_credibility`, `news_flow`, `market_sentiment`,
`fii_holding` / `dii_holding`, `promoter_pledge`, `delivery_percentage`,
`fno_positioning` / `put_call_ratio` / `implied_volatility`, `price_momentum`)
which moves price around fundamental value near-term and re-rates the
multiple over the medium term. Regulation is first-class (`regulatory_standing`,
`upi_market_share_cap`, `mdr_policy`). Adds two domain-specific relations,
`re_rates` (moves the multiple, not the cash flows) and `overhangs`
(structural ceiling / discount); `market_risk_appetite` is the single plug
where `../ontology/us-macro-domain.json` / `../ontology/fii-flows-domain.json`
feed in. `meta.how_to_read` lists value-drivers up/down and three reflexive
loops (momentum↔sentiment↔multiple positive; price→ESOP-cost→earnings
negative; price→cost-of-capital→multiple positive). Reference material
only — nothing in the codebase consumes it; tracked in git, an update
needs its own commit.

## hdfc-bank-growth-sentiment-domain.json

Another per-company graph in this folder, on the same schema. It is a
**prospect** graph for **HDFC Bank** (`hdfcb_stock_price` terminal), a
specialisation of `../ontology/large-cap-bank-domain.json` tilted to what
would RE-RATE the stock rather than a full valuation map: it keeps the
generic large-cap-bank mechanics (asset-quality cycle, capital, macro rate
transmission) only where they gate two prospect arms. The **growth arm** is
the post-HDFC-Ltd-merger normalisation — `cd_ratio_normalisation` (the
elevated `credit_deposit_ratio` grinding down as `deposit_growth` runs ahead
of `loan_growth`, which then *releases* loan growth), `nim_recovery_path`
and `merger_integration_drag` (low-spread mortgage mix + high-cost legacy
borrowings running off) → `net_interest_margin` → `return_on_assets` →
`sustainable_roe` → `pb_multiple`, plus `subsidiary_sotp_value` (HDB
Financial listed). The **sentiment / positioning arm** is `msci_foreign_room`
→ `passive_index_flow` (a dated MSCI Foreign-Inclusion-Factor step-up as the
one clean catalyst), `index_weight`, `relative_valuation_vs_icici` (the
P/B-discount-to-ICICI anchor), `analyst_consensus`, `price_momentum`,
`delivery_percentage`, `fno_positioning` — set against the
`ceo_succession` / `governance_quality` / `rbi_supervisory_standing`
overhang (Jagdishan retires 26 Oct 2026). Adds two relations beyond the
parent's set, `releases` (a self-imposed brake coming off) and `re_rates`;
reuses `erodes` / `overhangs`. Living `watch_next` (growth-prospect /
sentiment-prospect / risks / triggers). Reference material only — nothing
consumes it; tracked in git, an update needs its own commit.

## railtel-growth-prospects-domain.json

Another per-company graph in this folder, on the same schema
(`railtel_stock_price` terminal). Standalone — no Indian telecom-infra /
PSU-digitisation sector graph exists to specialise from. Maps **RailTel
Corporation** (Navratna CPSE, GoI 72.84%): a **growth arm**
(`government_digitisation_spend` + `railway_capex_cycle` +
`kavach_deployment` → `order_inflow` → `order_book`; `data_centre_business`
→ `telecom_services_revenue`) against a **margin arm** whose central drag
is `revenue_mix_shift` — the 4-5%-margin `projects_segment_revenue`
growing far faster than the 18-19%-margin `telecom_services_revenue`, so
top-line growth `dilutes` `blended_ebitda_margin` unless the data-centre /
O&M offset scales — plus a **working-capital arm** (`receivables_risk` /
`projects_segment_revenue` → `debtor_days` → `debtor_aging_provision` /
`operating_cash_flow` / `return_on_capital_employed`, the reason reported PAT
lags revenue) and a **valuation arm** (`psu_rerating_theme`, `overvaluation_concern`,
`execution_credibility`, `promoter_holding` OFS/thin-float overhang →
`railtel_pe_multiple`). Adds a `dilutes` relation; reuses `re_rates` /
`overhangs` and the `debt_to_equity` / `operating_cash_flow` /
`return_on_capital_employed` ids from `accounting-fundamentals-domain.json`.
Living `watch_next`. Reference material only — nothing consumes it; tracked
in git, an update needs its own commit.

## hindustan-copper-growth-prospects-domain.json

Another per-company graph in this folder, on the same schema
(`hindcopper_stock_price` terminal). Maps **Hindustan Copper Ltd**
(Miniratna CPSE, Ministry of Mines, GoI ~66%, India's only integrated
primary copper producer). Central tension: near-term earnings are a geared
bet on `lme_copper_price` on a small high-cost ore base (fixed costs →
`amplifies` relation for operating leverage), while the equity story is a
long-dated **volume arm** (`mine_expansion_plan` ~4→12.2 MTPA by FY31 →
`ore_production_volume` → `mic_production`, gated by `mine_development_lead_time`
/ `mdo_contract_model` / `capex_ramp`) — a `cost_of_production` / `ore_grade`
margin arm and a **scarcity-premium valuation arm** (`only_listed_copper_pure_play`
+ `india_copper_supply_deficit` + `critical_mineral_strategic_premium` +
`psu_rerating_theme` `re_rates` `hindcopper_pe_multiple`; `overvaluation_concern`
/ `execution_credibility` / `promoter_holding` cap it). **First company graph
to plug into a sector graph**: imports `metal_sector_prospect` /
`sector_pe_rerating` / `lme_base_metal_prices` from
`indian-metal-sector-signal-domain.json` as `external_plug` and reuses
`ev_grid_nonferrous_demand` / `inr_usd_rate_metal` / `global_recession_risk`
/ `fii_dii_flows_metal` from it by id; also reuses the railtel sentiment /
`execution_credibility` / `psu_rerating_theme` ids and the
accounting-fundamentals `debt_to_equity` / `operating_cash_flow` /
`return_on_capital_employed` ids. Adds an `amplifies` relation. Living
`watch_next`. Reference material only — nothing consumes it; tracked in
git, an update needs its own commit.

## oracle-growth-prospects-domain.json

Another per-company graph in this folder, on the same schema
(`orcl_stock_value` terminal). Maps **Oracle Corp (ORCL, NYSE)** — a
legacy database + applications franchise re-cast as the #3 AI-infrastructure
provider. What it maps: with demand contractually locked (`rpo_backlog`,
guided `oci_ramp_trajectory`), the contested question is whether Oracle can
fund and build capacity fast enough without the balance sheet breaking, and
whether a backlog concentrated in one counterparty (OpenAI / Stargate)
converts on schedule. Adds two relations beyond the Apple set, `funds` and
`gates`; plugs into the `ai-capex-cycle`, `us-macro` and
`accounting-fundamentals` graphs (the first company graph in this folder to
plug into a macro graph — the Fed-rate channel is first-order because the
buildout is debt-funded). Living `watch_next`. Reference material only —
nothing consumes it; tracked in git, an update needs its own commit.

## nvidia-growth-prospects-domain.json

Another per-company graph in this folder, on the same schema
(`nvda_stock_value` terminal). Maps **Nvidia (NVDA, NASDAQ)** — what sets
the stock when near-term demand is not the contested question: AI-capex
cycle durability, the gross-margin path under custom-ASIC / AMD / full-rack
mix pressure against the CUDA + roadmap moat, Nvidia's own role in circular
AI financing, and China as two-sided optionality. Reuses
`nvidia_datacenter_revenue` as a shared node id with
`../ontology/ai-capex-cycle-domain.json` (adds the company-internal demand
drivers underneath that graph's buildout signal) and plugs into the
AI-capex-cycle, `us-macro` and `accounting-fundamentals` graphs. Adds one
relation, `erodes`. Living `watch_next`. Reference material only — nothing
consumes it; tracked in git, an update needs its own commit.

## broadcom-growth-prospects-domain.json

Maps **Broadcom (AVGO, NASDAQ)** on the AMD/NVDA sibling schema
(`avgo_stock_value` terminal). Broadcom is the custom-silicon (XPU) and AI
networking supplier plus a VMware software annuity, not a merchant-GPU
vendor: the contested axes are whether `custom_xpu_design_wins` convert at
the guided cadence against `marvell_google_share_risk`, how far
`ai_mix_margin_dilution` pulls `gross_margin`, the reported up-to-~$100B
Anthropic-linked debt package (`ai_infra_debt_overhang`), and why a
beat-and-raise sold off on 3x volume (`earnings_surprise`, 09-03). Imports
`ai_capex_cycle_trajectory` / `ai_capex_bubble_risk` and
`fed_funds_rate` / `us_treasury_yields` as external plugs. Living
`watch_next` keyed to the est. 2026-12-10 Q4 FY26 print. Hock Tan's
multi-year AI revenue targets are secondary-sourced and marked unverified.

## amd-growth-prospects-domain.json

The sibling graph to `nvidia-growth-prospects-domain.json`, on the same
schema (`amd_stock_value` terminal). Maps **AMD (NASDAQ)** — the #2
merchant-GPU vendor's growth story, distinct from Nvidia's near-monopoly
framing: whether the newly-disclosed MI400/MI450 hyperscaler backlog
(OpenAI 6GW, Meta $60B/5yr, Oracle 50k GPUs) converts to shipped revenue
on schedule, whether `rocm_software_maturity` closes enough of the gap to
Nvidia's CUDA moat (`nvda_competition`) to hold pricing power as Data
Center becomes the dominant revenue mix, whether `server_cpu_share_gains`
(EPYC vs Intel Xeon) keep compounding as the steadier second growth leg,
and how much of the 2026 re-rating past $1T market cap is durable
earnings-power growth vs a momentum overshoot the Street's own consensus
targets haven't caught up to. Reuses `ai_compute_demand`,
`hyperscaler_capex`, `custom_silicon_share`, `cowos_advanced_packaging`,
`hbm_supply`, `leading_edge_foundry_capacity` and `china_market_access` by
id from the NVDA sibling graph / `../ontology/ai-capex-cycle-domain.json`,
and `free_cash_flow`/`buyback_activity`/`return_on_capital_employed` from
`accounting-fundamentals-domain.json`. Plugs into the AI-capex-cycle and
`us-macro` graphs. Adds one relation beyond the NVDA set, `gates` (the
TSMC-ecosystem supply-chain bottleneck AMD shares with Nvidia). Linked
from `stock_tracker/configs/amd.json`'s `knowledge_graph` field. Living
`watch_next`. Reference material only — nothing consumes it; tracked in
git, an update needs its own commit.

## micron-growth-prospects-domain.json

The memory-layer sibling to the NVDA / AMD / Oracle graphs, on the same
schema (`mu_stock_value` terminal). Maps **Micron Technology (MU,
NASDAQ)**. Demand is not the contested question, since HBM is sold out
through 2026. The contested variable is `memory_cycle_duration`: how long
`hbm_wafer_tradeoff` (an HBM bit uses ~3x the wafer area of a
conventional DRAM bit) keeps `industry_dram_supply_growth` short before
`industry_memory_capex`, CXMT and a Samsung HBM4 qualification catch up.
It also asks whether `hbm_structural_premium` ("memory is no longer a
commodity") beats the historical `peak_cycle_multiple_compression`. At a
peak, the two value halves pull against each other: record `gross_margin`
lifts EPS but also feeds multiple compression. Reuses `ai_compute_demand`,
`inference_demand`, `hyperscaler_capex`, `hbm_supply` and
`china_market_access` by id. Imports `ai_capex_cycle_trajectory` /
`ai_capex_bubble_risk` and `fed_funds_rate` / `us_treasury_yields` as
`external_plug`. Reuses `free_cash_flow` / `buyback_activity` from
`accounting-fundamentals-domain.json`. Living `watch_next` keyed to the
2026-09-30 FQ4 print. Reference material only; tracked in git, an update
needs its own commit.

## cmg-growth-prospects-domain.json

Another per-company graph in this folder, on the same schema
(`cmg_stock_value` terminal). Maps **Chipotle Mexican Grill (CMG, NYSE --
not Nasdaq)**. Unit growth (350-370 openings a year, ~80% with a
Chipotlane, `new_unit_returns`) is the durable engine; the contested
variables are `comparable_sales` (+2.2% Q2 FY26, guided ~+1% for Q3 with a
~200bp cyclospora hit) and `restaurant_level_margin` (25.2%, down from
27.4% on beef, labor and deliberate hospitality reinvestment, with
`pricing_vs_inflation_gap` negative). The multiple has de-rated to ~29x, so
the question is whether comps stabilise and margin finds a floor. The
Starbucks takeover chatter (`takeover_speculation`) is marked unverified.
Standalone: shares `earnings_power` / `valuation_multiple` /
`consumer_discretionary_spending` / `comparable_sales` ids with the
Lululemon / Victoria's Secret graphs and imports
`fundamental_accounting_value` as `external_plug`. Living `watch_next`
keyed to the 2026-10-28 Q3 print. Reference material only; tracked in git,
an update needs its own commit.

## finolex-cables-growth-prospects-domain.json

Another per-company graph in this folder, on the same schema
(`fincables_stock_price` terminal). Standalone. Maps **Finolex Cables**
(FINCABLES.NS): electrical-cables (housing-cycle proxy, stable margin) vs
communication-cables (optical fibre, currently margin-inflated by legacy
inventory, guided to normalise — the central tension against a ~28x P/E),
plus the Chhabria promoter-group structure (Finolex Industries PVC
related party, 2016–2023 family succession dispute, resolved) and a fresh
conglomerate-entry threat (UltraTech, Adani). Adds `cushions` / `threatens`
relations; reuses `accounting-fundamentals-domain.json` ids. Living
`watch_next`. Reference material only; tracked in git, an update needs
its own commit.

## siemens-energy-india-growth-prospects-domain.json

Another per-company graph in this folder, on the same schema
(`enrin_stock_price` terminal). Maps **Siemens Energy India** (ENRIN.NS,
June-2025 demerger from Siemens Ltd, Siemens Energy AG 75%): a
transmission arm (grid / renewable-evacuation / datacentre capex ->
`order_book`, gated by `transformer_capacity_expansion`) and a generation
arm (industrial turbines + installed-base service, private capex) feeding
earnings, against a ~70x multiple resting on `mnc_parent_premium` -- exposed
to the parent's Omterra rebrand, `south_asia_sales_rights` (exports only via
parent routing), `chinese_bidder_entry` and Hitachi / GE Vernova rivalry for
lumpy HVDC awards. Imports `government_capex` / `private_capex_cycle` from
`../ontology/india-macro-domain.json` and `datacenter_power_demand` from
`../ontology/ai-capex-cycle-domain.json` as `external_plug`; reuses
accounting-fundamentals and shared sentiment / order-book ids. SEIL's
financial year is Oct-Sep -- media often mislabel quarters on an Apr-Mar
year. Living `watch_next`. Reference material only; tracked in git, an
update needs its own commit.

## indian-banking-sector-signal-domain.json

A **sector-level graph**, same schema, covering the Nifty Bank complex
(HDFC Bank, ICICI Bank, SBI, Kotak Mahindra, Axis Bank, PNB and the wider
PSU cohort). Distinct from `../ontology/large-cap-bank-domain.json` (a
per-company valuation ontology): this graph reuses that ontology's core
mechanics as AGGREGATE system-wide variables and adds sector-only layers —
the PSU-vs-private valuation/asset-quality convergence trade, the
FCNR(B) liquidity surge (this graph's tailwind read of the same event
`../ontology/nri-deposit-reserve-route-domain.json` treats as a
reserve-quality risk), and Bank Nifty's ~35%+ Nifty 50 weight. The
sector's defining feature is that its "commodity price" is the RBI's own
policy rate and system liquidity — domestically controlled, not an
imported global price — making cyclicality more forecastable but the
offsetting overhang (asset-quality shocks, regulatory action, a
reversible PSU-vs-private re-rating) more idiosyncratic. Terminal node
`banking_sector_prospect` = `sector_earnings_growth` × `sector_pb_multiple`,
net of `consensus_crowding_risk`. Living `watch_next`. Reference material
only; tracked in git, an update needs its own commit.

## indian-nbfc-sector-signal-domain.json

A **sector-level graph**, same schema. Segment-first (gold loan / vehicle
finance / housing finance / infra-PSU / microfinance), not mechanism-first
like `indian-banking-sector-signal-domain.json`, because "NBFC" is not one
business. Core structural difference from banks: mostly non-deposit-funded
→ `alm_mismatch_risk` has no banking-graph analogue. Regulatory nodes wired
to `../ontology/india-macro-domain.json` via `external_plug` imports
(`nbfc_regulation`, `scale_based_regulatory_framework`,
`prompt_corrective_action_framework`). Terminal node
`nbfc_sector_prospect` = `nbfc_earnings_growth` × `nbfc_valuation_multiple`,
net of `consensus_crowding_risk`. Living `watch_next`. Reference material
only; tracked in git, an update needs its own commit.

## indian-fmcg-sector-signal-domain.json

A **sector-level graph**, same schema, covering the Indian FMCG complex
(HUL, ITC, Nestle India, Britannia, Dabur, Marico, Godrej Consumer,
Colgate-Palmolive, Tata Consumer and peers). FMCG in September 2026 is a
policy-driven volume-inflection story layered on a persistently rich
multiple: GST 2.0 rate cuts are lifting `rural_urban_demand_mix` (rural
volumes running well ahead of urban) even as `input_cost_inflation`
squeezes margins, with companies absorbing cost via `price_hike_restraint`
to protect the volume tailwind; `quick_commerce_disruption` is separately
reshaping channel economics away from `general_trade_channel`. Terminal
node `fmcg_sector_prospect` = `sector_earnings_growth` (volume recovery
net of margin compression) × `sector_pe_multiple`, net of
`consensus_crowding_risk`. Living `watch_next`. Reference material only;
tracked in git, an update needs its own commit.

## indian-realty-sector-signal-domain.json

A **sector-level graph**, same schema, covering the Indian listed
real-estate complex (DLF, Godrej Properties, Oberoi Realty, Prestige,
Sobha, Macrotech/Lodha, plus the listed office REITs). Two-speed regime:
residential is past peak (launches outpacing sales, rising unsold
inventory) while commercial office/GCC leasing and REIT expansion are the
strongest engine, with a rate-cut tailwind offset by construction-cost
inflation. Terminal node `realty_sector_prospect` =
`residential_earnings_growth` + `commercial_leasing_growth` (the two
divergent engines) × `sector_pe_multiple`, net of `consensus_crowding_risk`
and `unsold_inventory_overhang`. Living `watch_next`. Reference material
only; tracked in git, an update needs its own commit.

## indian-metal-sector-signal-domain.json

A **sector-level graph**, same schema, covering the Nifty Metal complex
(ferrous: Tata Steel, JSW Steel, SAIL, JSPL, NMDC; non-ferrous/mining:
Hindalco, Vedanta, Hindustan Zinc, NALCO; Coal India as feedstock). The
sector's defining feature is that its earnings are set almost entirely by
GLOBAL commodity prices (LME base metals, seaborne iron ore, coking coal)
India cannot influence, layered under a protectionist DOMESTIC
trade-policy shield (the Dec-2025 steel safeguard + anti-dumping duties)
that decouples domestic pricing from the global benchmark for a finite
window. The central judgment call is how much of `sector_earnings_growth`
is genuine structural demand (India infra-led steel, EV/grid-led
non-ferrous) versus a policy-shielded, time-limited spread that reverts
once the safeguard duty steps down or China's capacity cuts/exports shift
again. Terminal node `metal_sector_prospect` = `sector_earnings_growth` ×
`sector_pe_multiple`, net of `consensus_crowding_risk`.
`hindustan-copper-growth-prospects-domain.json` is the first company
graph to plug into this one (see its section above). Living `watch_next`.
Reference material only; tracked in git, an update needs its own commit.

## indian-it-services-sector-signal-domain.json

A **sector-level graph**, same schema, covering the Indian IT
services/outsourcing complex (TCS, Infosys, HCLTech, Wipro, Tech Mahindra
and the mid-cap tier). Unlike the other sector graphs' overheat framing,
IT services has DE-RATED hard and trades below its own historical
multiple, so the live judgment call is whether that de-rating is a
justified structural re-pricing (`genai_cannibalization_risk`,
`gcc_competition`) or an overcorrection — captured in
`structural_derating_risk`, with consensus crowding running the other
direction here (`narrative_pessimism_crowding`, a crowded BEARISH story).
Terminal node `it_services_sector_prospect` = `sector_earnings_growth` ×
`sector_pe_multiple`, net of `consensus_crowding_risk`. Imports six
`external_plug` nodes — `fed_funds_rate`, `us_treasury_yields`,
`inr_strength`, `global_risk_sentiment` and `ai_borrowing` from
`../ontology/us-macro-domain.json`, and `fii_equity_flows` from
`../ontology/fii-flows-domain.json` — wiring the US-rate / dollar /
risk-appetite / AI-capex-financing / foreign-flow channels into
`us_client_budget_uncertainty`, `sector_pe_multiple`,
`rupee_depreciation`, `hyperscaler_capex` and `fii_dii_flows_it`;
`global_risk_sentiment` is the shared id between the two source graphs.
`tcs-growth-prospects-domain.json` specialises this graph (see below).
Living `watch_next`. Reference material only; tracked in git, an update
needs its own commit.

## indian-auto-ancillary-sector-signal-domain.json

A **sector-level graph**, same schema, covering the Indian auto-components
complex (Bosch India, Samvardhana Motherson, UNO Minda, Bharat Forge,
Sona BLW, Endurance Technologies, Sundram Fasteners, Exide/Amara Raja and
peers — OEM-facing Tier-1/2 suppliers plus the aftermarket). The sector's
defining feature is a structural fork baked into `content_per_vehicle`:
the EV transition simultaneously creates new, higher-value component
categories (motors, battery thermal management, power electronics) and
threatens to obsolete the legacy ICE driveline base (engines,
transmissions, exhaust/fuel systems) much of the listed sector's earnings
still come from — so the same trend is both the sector's biggest
`growth_driver` and its biggest overhang, and which side dominates for a
given company is the central judgment call this graph is built to inform.
Terminal node `auto_ancillary_sector_prospect` = `sector_earnings_growth`
× `sector_pe_multiple`, net of `consensus_crowding_risk`.
`boschltd-growth-prospects-domain.json` and
`tata-motors-cv-growth-prospects-domain.json` specialise the demand side
from this graph (see below). Living `watch_next`. Reference material
only; tracked in git, an update needs its own commit.

## indian-chemical-sector-signal-domain.json

A **sector-level graph**, same schema, covering the Indian
specialty/commodity/agro chemical complex (SRF, Aarti Industries, Navin
Fluorine, PI Industries, Deepak Nitrite, Vinati Organics, Atul, UPL and
peers). The goal is a forward-looking READ on the sector rather than a
single stock's price: is it in a genuine growth phase, riding a tailwind,
sitting under an overhang, overheated, or a dangerously crowded consensus
trade. Terminal node `chemical_sector_prospect` = `sector_earnings_growth`
(the structural side) × `sector_pe_multiple` (the sentiment/positioning
side), with `consensus_crowding_risk` as the thing that turns an
otherwise sound growth story dangerous. Three company graphs specialise
from it — `deepak-nitrite-`, `anupam-rasayan-` and
`tata-chemicals-growth-prospects-domain.json` (see below). Living
`watch_next`. Reference material only; tracked in git, an update needs
its own commit.

## indian-gold-jewellery-sector-signal-domain.json

A **sector-level graph**, same schema, covering the listed Indian
organised jewellery-retail complex (Titan/Tanishq, Kalyan Jewellers,
Senco Gold, PC Jeweller, Thangamayil Jewellery, Vaibhav Global) plus the
unorganised trade it is taking share from. The sector's defining feature
is gold's DUAL IDENTITY as both ornament (consumption motive) and store of
value (investment motive, competing with SGB/digital gold/ETFs), so a
rising gold price is not unambiguously bad the way a rising input cost is
elsewhere — it inflates revenue and investment demand even as it dampens
buyer volumes and grammage. The central judgment call is how much of
`sector_earnings_growth` is durable structural formalisation (organised
share gains, hallmarking/GST-driven) versus a gold-price-inflation revenue
illusion a correction would expose. Terminal node
`gold_jewellery_sector_prospect` = `jewellery_sector_earnings_growth` ×
`jewellery_sector_pe_multiple`, net of `consensus_crowding_risk` and
`gold_price_correction_risk`. `thangamayil-jewellery-growth-prospects-domain.json`
specialises from it (see below). Living `watch_next`. Reference material
only; tracked in git, an update needs its own commit.

## apple-growth-prospects-domain.json

A **standalone graph**, same schema as `../ontology/us-macro-domain.json`,
of the terms that decide Apple's (AAPL) growth trajectory and stock
outlook. Terminal node `aapl_stock_value`; three structural arms feed
`earnings_power` — ecosystem/installed-base, AI-repositioning
(Gemini-powered Siri), and margin/capital-return — with a regulatory
overhang dragging on `services_revenue` and `valuation_multiple`. Every
term is defined only in terms of other terms in this graph;
`global_consumer_spending` is the single macro plug, standing in for a
us-macro/fii-flows-style graph if one is ever wired in. Since 2026-10-06
it also imports three `external_plug` nodes: `dram_contract_price` and
`ai_agent_deployment` from `../ontology/ai-capex-cycle-domain.json`, and
`meta_muse_agent` from `../ontology/us-frontier-ai-labs-domain.json`. They
feed the native `hardware_bom_cost` (memory BOM squeeze on `gross_margin`) and
`agent_disintermediation` (third-party agents threatening `app_store_revenue`).
`ceo_transition` is a shared id with the Lululemon graph.
Reference material only, tracked in git; an update needs its own commit.

## icici-bank-growth-prospects-domain.json

A **standalone graph**, same schema as `../ontology/large-cap-bank-domain.json`,
specialised to ICICI Bank (ICICIBANK.NS) and tilted toward GROWTH rather
than a full valuation map. Terminal node `icicibank_stock_price`; every
term is defined only in terms of other terms in this graph. Parent
vocabulary is `../ontology/large-cap-bank-domain.json`;
`../ontology/us-macro-domain.json` / `../ontology/fii-flows-domain.json`
plug in at `policy_rate_cycle` / `fii_ownership_headroom`, and
`return_on_assets` imports `accounting-fundamentals-domain.json`'s
`fundamental_accounting_value`. Reference material, not a live data feed;
tracked in git, an update is its own commit.

## tcs-growth-prospects-domain.json

Specialises `indian-it-services-sector-signal-domain.json` down to TCS
specifically; reuses that graph's vocabulary unchanged except where a
node redefines it for TCS's own numbers. Terminal node `tcs_stock_price`.
No formal cross-file edges to the sector graph (see that file's own nodes
for the sector-wide read) — node/edge definitions carry the substance, not
this summary. Reference material, not a live data feed; tracked in git,
an update is its own commit.

## ltts-growth-prospects-domain.json

Specialises `indian-it-services-sector-signal-domain.json` down to **L&T
Technology Services** (LTTS.NS), an engineering-R&D outsourcer and listed L&T
subsidiary; reuses the sector ids where the concept is the same. Terminal node
`ltts_stock_price` = `ltts_earnings_growth` x `ltts_pe_multiple`. Arms: demand
(`er_d_outsourcing_demand`, `auto_oem_rd_cycle` -> `mobility_segment`,
`sustainability_segment`, `tech_segment`), margin (`utilization_rate`,
`swc_divestiture`, `rupee_depreciation` vs `wage_hike_cycle`) and valuation
(`guidance_credibility` vs `structural_derating_risk`). Distinctive nodes:
`cc_vs_rupee_growth_gap` (Q1FY27 +11.5% rupee vs +1.9% CC) and
`q2_fy27_results_catalyst` (2026-10-19). Reference material only; tracked in
git, an update needs its own commit.

## lululemon-growth-prospects-domain.json

A **standalone graph**, same schema as `../ontology/us-macro-domain.json`,
of the terms that decide Lululemon's (LULU) growth trajectory and stock
outlook. Terminal node `lulu_stock_value`; two structural arms feed it —
GROWTH (international/China, men's, digital, store productivity) and
RECOVERY/RISK (North America comp weakness, tariff cost, CEO transition),
currently the dominant swing factor. Every term is defined only in terms
of other terms in this graph; `consumer_discretionary_spending` is the
single macro plug, and `accounting-fundamentals-domain.json`'s
`fundamental_accounting_value` is imported as a second plug into
`earnings_power`. Reference material only, tracked in git; an update
needs its own commit.

## victorias-secret-growth-prospects-domain.json

A **standalone graph**, same schema as `../ontology/us-macro-domain.json`
and sibling to `lululemon-growth-prospects-domain.json`, of the terms that
decide Victoria's Secret & Co's (VSXY) growth trajectory and stock
outlook. Terminal node `vsxy_stock_value`; two structural arms feed it —
GROWTH (bra authority, PINK, beauty, international/digital) and
RISK/OVERHANG (activist campaign, net debt, share loss to SKIMS/Savage X
Fenty) — and every term is defined only in terms of other terms in this
graph. `consumer_discretionary_spending` is the single macro plug,
standing in for a us-macro/fii-flows-style graph if one is ever wired in.
Reference material only, tracked in git; an update needs its own commit.

## happiest-minds-growth-prospects-domain.json

A **standalone graph**, same schema as the other company graphs, for
HAPPSTMNDS.NS. Terminal node `happstmnds_stock_price`. It spans two
regimes the market blends by `deal_completion_probability` rather than
picking between: a STANDALONE going-concern arm (revenue growth,
digital/AI mix, margin, cash return, the multiple mid-cap IT earns) and a
MERGED-ENTITY arm (the announced amalgamation into ITC Infotech — the
fixed 25:81 swap into `merged_entity_value`, its strategic-rationale
build, and the ITC-Ltd reverse-listing re-rating). `deal_break_risk` is
the discontinuous event that drops the merged-arm weight to zero. Every
term is defined only in terms of other terms here; numbers live on node
`metric` fields, mechanisms on edges. Reference material only, tracked in
git; an update needs its own commit.

## deepak-nitrite-growth-prospects-domain.json

A **standalone graph** specialised to Deepak Nitrite (DEEPAKNTR.NS) and
tilted toward GROWTH/PROSPECT rather than a full valuation map — the
sibling of `icici-bank-growth-prospects-domain.json` /
`hdfc-bank-growth-sentiment-domain.json` but for a specialty/commodity
chemicals name. Terminal node `deepakntr_stock_value` = `earnings_power`
× `valuation_multiple`. The company's story is a pivot: a cyclical,
China-exposed phenol/acetone commodity base (Phenolics segment, via
subsidiary Deepak Chem Tech / DCTL) funding a multi-year
backward-and-forward integration into India's first domestic
polycarbonate/BPA ecosystem plus fluorochemicals and specialty Advanced
Intermediates — so the graph's central tension is
`capacity_utilization_phenolics` + `phenol_acetone_spread` (near-term,
cyclical, China-exposed) against `polycarbonate_bpa_project` +
`advanced_intermediates_segment` (multi-year, structural, execution- and
demand-dependent). `indian-chemical-sector-signal-domain.json` is the
parent sector graph this specialises from; `china_oversupply_phenol` and
`anti_dumping_duty_protection` are this company's instances of that
graph's `chinese_oversupply_dumping` / `anti_dumping_duties_india` nodes.
Reference material only, tracked in git; an update needs its own commit.

## anupam-rasayan-growth-prospects-domain.json

A **standalone graph** specialised to Anupam Rasayan India (ANURAS.NS)
and tilted toward GROWTH/PROSPECT rather than a full valuation map — the
sibling of `deepak-nitrite-growth-prospects-domain.json` but for a
custom-synthesis/CDMO specialty-chemicals name rather than a
phenol/acetone commodity-plus-pivot story. Terminal node
`anuras_stock_value` = `earnings_power` × `valuation_multiple`. The
company's story is a rapid platform build: a legacy India custom-synthesis
(CRAMS) business for global agrochem and pharma innovators,
backward-integrated into fluorination chemistry via the Tanfac Industries
acquisition, now bolted onto a US specialty-chemicals manufacturer
(Jayhawk Fine Chemicals, $150M, closed Feb 2026) to become a
globally-integrated CDMO platform reaching into semiconductor/electronics
and EV-battery end markets — funded by a rapid, debt-heavy string of
acquisitions rather than DEEPAKNTR's single organic mega-project.
`indian-chemical-sector-signal-domain.json` is the parent sector graph
this specialises from; `custom_synthesis_manufacturing_demand` and
`r_and_d_moat` there are this company's core identity, and
`china_oversupply_dumping` / `capex_execution_risk` are shared overhangs.
Reference material only, tracked in git; an update needs its own commit.

## tata-chemicals-growth-prospects-domain.json

A **standalone graph** specialised to Tata Chemicals (TATACHEM.NS) and
tilted toward GROWTH/PROSPECT rather than a full valuation map — the
third chemicals-name sibling of `deepak-nitrite-` and
`anupam-rasayan-growth-prospects-domain.json`, but shaped very
differently: a diversified basic-and-specialty-chemicals major (India's
and one of the world's largest soda ash producers, plus a Tata
Sons-backed conglomerate balance sheet) rather than a pure
specialty-chemicals compounder. Terminal node `tatachem_stock_value` =
`earnings_power` × `valuation_multiple`. The company's central tension is
a newly-reorganised three-segment structure (`industrial_essentials_segment`,
`living_essentials_segment`, `farm_essentials_segment`) built explicitly
to show the market how much of the business is genuinely non-cyclical,
set against a cyclical global soda ash downturn currently dragging the
largest segment into a reported operating loss, a UK restructuring program
cutting legacy capacity, and a conglomerate-scale debt/asset-monetisation
story rather than a single flagship capex project.
`indian-chemical-sector-signal-domain.json` is the parent sector graph
this specialises from (`custom_synthesis_manufacturing_demand` there is
not this company's story — Tata Chemicals is a bulk/basic-chemicals name,
closer to that graph's `chinese_oversupply_dumping` /
`capacity_capex_cycle` / `debt_leverage_sector` nodes); reuses
`china_property_downturn` and `global_recession_risk` directly from the
Deepak Nitrite / Anupam Rasayan graphs, and `debt_to_equity` /
`operating_cash_flow` / `return_on_capital_employed` /
`capex_execution_risk` from `accounting-fundamentals-domain.json` for
direct cross-graph comparability. Reference material only, tracked in
git; an update needs its own commit.

## tata-motors-cv-growth-prospects-domain.json

A **standalone graph** specialised to Tata Motors Ltd (NSE: TMCV,
formerly TML Commercial Vehicles Ltd) — the commercial-vehicle-only
entity created by the October 2025 Tata Motors demerger (CV listed
separately in November 2025; the passenger-vehicle-plus-JLR business now
trades separately as Tata Motors Passenger Vehicles Ltd / TMPV). Terminal
node `tmcv_stock_value` = `earnings_power` × `valuation_multiple`. The
company's central story is now a fork rather than a single narrative: the
original pure-play-demerger re-rating case (net-cash balance sheet,
M&HCV market leadership, SCV share loss to Mahindra & Mahindra as the
counter-thread) is being overtaken by a live, in-progress all-cash
acquisition of European truckmaker Iveco Group that would turn TMCV from
an India-centric leader into a top-tier global CV maker while reversing
the net-cash position via a debt-funded bridge loan and adding real
integration-execution risk. Point-in-time readings (deal size,
tender-window dates, combined-entity scale, current financials, price)
live in `watch_next`. `indian-auto-ancillary-sector-signal-domain.json`
is the sibling sector graph this specialises the demand side from
(`commercial_vehicle_cycle`, `scrappage_policy`,
`commodity_cost_volatility`, `ev_penetration_rate`,
`capex_execution_risk` are reused ids); `debt_to_equity`,
`operating_cash_flow` and `return_on_capital_employed` are reused from
`accounting-fundamentals-domain.json`. Living `watch_next`. Reference
material only; tracked in git, an update needs its own commit.

## tata-motors-pv-jlr-growth-prospects-domain.json

A **standalone graph** specialised to Tata Motors Passenger Vehicles Ltd
(NSE: TMPV, BSE: 500570) — the JLR-plus-India-PV-plus-EV entity that
retained the original Tata Motors listing after the October 2025 demerger
(1:1 share swap, effective 1 Oct 2025, record date 14 Oct 2025;
price-discovered at Rs 400 on 14 Oct 2025). The commercial-vehicle
business split off separately as TMCV (see
`tata-motors-cv-growth-prospects-domain.json`, the sibling graph this
shares several reused ids with). Terminal node `tmpv_stock_value` =
`earnings_power` × `valuation_multiple`. The dominant story of the period
is JLR's August-September 2025 cyberattack: a five-week UK production
halt (the costliest cyber event in UK history, ~GBP1.9bn total UK
economic cost) that dragged consolidated FY26 free cash flow from
+Rs 22,236cr to -Rs 26,823cr and flipped the balance sheet from
Rs 1,018cr net cash (end-FY25) to Rs 30,710cr net debt (end-FY26) — the
sharp counterpoint the sibling TMCV graph's `net_cash_position` node
explicitly contrasts itself against. Layered on top: a structural JLR
China retreat (local manufacturing ended July 2026, sales -26.2%),
delayed JLR EV launches (Range Rover Electric, first electric Jaguar,
Defender EV all pushed back), a capped-not-removed US tariff (27.5% cut
to 10% under a 100,000-unit annual quota), and a still-strong India
PV+EV franchise (#2 overall) whose EV share is eroding as
`india_pv_competition_ev_erosion` materialises and whose margin recovery
is real but volatile quarter to quarter. Analyst opinion is unusually
split, bull and bear targets far apart, reflecting real disagreement over
how much of the cyberattack disruption is one-off vs structural.
Point-in-time readings (EV share, broker targets, price, net debt) live
in `watch_next`. Reference material only; tracked in git, an update needs
its own commit.

## boschltd-growth-prospects-domain.json

A **standalone graph** specialised to Bosch Ltd (NSE: BOSCHLTD, BSE:
500530), the ~70%-owned Indian listed subsidiary of Robert Bosch GmbH and
India's auto-ancillary bellwether. Terminal node `bosch_stock_value` =
`earnings_power` × `valuation_multiple`. The company's central story is a
live pivot: a legacy diesel/gasoline fuel-injection (Mobility Powertrain)
earnings base directly exposed to `ice_component_obsolescence_risk` is
being deliberately de-risked via `powertrain_agnostic_derisking` — most
concretely the July 2026 `rbic_acquisition` (Bosch Chassis Systems India /
ABS-ESP braking business, Rs 9,068.68 cr, bought from parent-linked
entities) plus two 2026 JVs (`taco_jv_eaxle`, `tsf_group_jv_air_systems`)
— while `valuation_multiple` already prices in much of this at ~60x PE
against a mostly Hold-rated sell-side.
`indian-auto-ancillary-sector-signal-domain.json` is the sibling sector
graph this specialises the demand side from
(`ice_component_obsolescence_risk`, `ev_penetration_rate`,
`r_and_d_engineering_moat`, `oem_pricing_power`,
`commodity_cost_volatility`, `capex_execution_risk`,
`premiumization_adas_content`, `retail_narrative_crowding` are reused
ids, and this graph is one of the named large-cap examples in that sector
graph's `overheat_lens`); `other_income`, `related_party_transactions`,
`dividend_payout_ratio`, `return_on_capital_employed`, `capex_intensity`,
`one_off_reliance` are reused from `accounting-fundamentals-domain.json`.
Reference material only; tracked in git, an update needs its own commit.

## thangamayil-jewellery-growth-prospects-domain.json

A **standalone graph**, same schema as `../ontology/` graphs, specialised
to Thangamayil Jewellery (THANGAMAYL.NS) — not the full sector story but
what differentiates THIS name from Titan/Kalyan/Senco within the same
gold rally: deep Tamil Nadu / South India concentration, small-cap
microstructure (ASM Stage 1 surveillance, tightened circuit band, elevated
margin), and revenue exposure to NRI West-Asia remittance-funded gold
demand. The fundamental × sentiment spine reuses the shared cross-graph
ids `earnings_power` / `valuation_multiple` / `delivery_percentage` rather
than stock-name-prefixed variants, so `merge_graphs.py --trace` lines it
up with the other company graphs; only the terminal node
`thangamayl_stock_prospect` keeps a slug prefix. Parent sector vocabulary
is `indian-gold-jewellery-sector-signal-domain.json` —
`domestic_gold_price`, `organized_retail_formalisation`,
`consumer_gold_price_elasticity`, `government_gold_conservation_campaign`,
`gold_metal_loan_funding` and `studded_jewellery_mix` plug in from there
as `external_plug` rather than being redefined here. Reference material,
not a live data feed; tracked in git, an update is its own commit.

## ihcl-growth-prospects-domain.json

A **standalone graph** for The Indian Hotels Company Limited
(INDHOTEL.NS), the Tata Group's hospitality flagship (Taj / SeleQtions /
Vivanta luxury-to-upscale tier plus the Ginger/Ama/Tree of Life/Qmin
"growth businesses" vertical), net-cash and 38.12% Tata Sons-owned.
Terminal node `ihcl_stock_price` = `ihcl_earnings_growth` ×
`ihcl_pe_multiple`. Central tension: a genuine, executing asset-light
room-and-fee-growth story (17 consecutive record quarters, 645-hotel
signed portfolio, Accelerate 2030 target of 700+ hotels / Rs 15,000 Cr
revenue) priced at a rich, growth-story multiple (P/E ~48-49x, well above
its own 3-year average of ~63.55x compressing but still premium, and more
than double EIH Associated Hotels' ~20x) that leaves little room for
execution slippage. Reference material only; tracked in git, an update
needs its own commit.

## data-patterns-growth-prospects-domain.json

A **standalone graph** mapping what sets the price of Data Patterns
(India) Ltd (DATAPATTNS.NS), a privately-promoted (Srinivasagopalan
family, ~42.4% holding) vertically-integrated defence & aerospace
electronics DAS (design-develop-build-test-supply-maintain) house —
radars, electronic warfare, avionics, communication/satellite systems and
BrahMos fire-control/seeker work, sold almost entirely to HAL, BEL, ECIL,
BrahMos Aerospace, DRDO and the armed forces. Terminal node
`data_patterns_stock_price` = `data_patterns_earnings_growth` ×
`data_patterns_pe_multiple`, net of overhangs. Central tension: order-book
growth and policy tailwind (Atmanirbhar Bharat indigenisation lists, DAP
offset/indigenisation clauses) are real and multi-year, but Q1 FY27
already showed EBITDA margin (27%) running well below the FY27 guide
(35-40%) while PAT fell YoY even as revenue grew — and the stock trades
near 95x trailing P/E with almost no valuation cushion, on a
single-customer-class base (defence PSUs / DRDO) subject to lumpy,
trial-gated order timing. The Wyckoff read flipped from Accumulation-D to
Distribution-C on 2026-09-15 (score 65, conf 70) on a sector-wide (not
company-specific) -6.2% single-day drop alongside BEL/HAL/BDL weakness.
Reuses `debt_to_equity` / `operating_cash_flow` /
`return_on_capital_employed` from `accounting-fundamentals-domain.json`
and the shared sentiment ids (`market_sentiment`, `price_momentum`,
`delivery_percentage`, `fno_positioning`, `analyst_consensus`,
`promoter_holding`) by id. Reference material, not a live data feed;
tracked in git, an update is its own commit.

## pine-labs-growth-prospects-domain.json

A **standalone graph** mapping Pine Labs Ltd (PINELABS.NS/BSE 544606), a
merchant-payments platform (POS/Digital Checkout Points, prepaid
gift-card issuance via the legacy Qwikcilver platform, embedded merchant
lending, and cross-border payments via Setu/Fave) — distinct in mix from
Paytm's UPI/consumer-lending business (tracked separately), so no sector
graph exists to specialise from. Terminal node `pine_labs_stock_value` =
`earnings_power` (built from the three revenue segments —
`digital_checkout_points_revenue`, now the largest at ~29% of Q1 FY27
revenue; `prepaid_processing_revenue`, historically ~30% and structurally
shrinking; `financial_services_revenue`) × `valuation_multiple` (rich as
of 2026-09-21: P/E ~134x, P/B ~55x). The defining structural feature is
governance: Category (A) Promoter & Promoter Group is confirmed entirely
blank in the FY27-Q1 BSE shareholding filing — `no_promoter_structure` —
with the cap table instead concentrated in PE/strategic holders (Peak XV
16.7%, PayPal 4.9%, Mastercard 4.3%, Temasek-linked MacRitchie 5.8%,
Alpha Wave 3.1%, Sofina 1.5%), each a `strategic_investor_exit_risk`
independent of a long-term promoter's horizon — Mastercard's full 4.31%
exit via a Citi-led block deal (Rs892cr at a Rs179.50 floor, 09-21/22)
is the first realised instance. Also carries the Wyckoff-adjacent
`delivery_percentage` flag: only 21% on the 09-11 SOS breakout (largest-
volume session in the Spring→SOS→BUEC sequence) vs 40-50% typical
earlier, read as thin/speculative rather than corroborating. Imports
`fundamental_accounting_value` from `accounting-fundamentals-domain.json`
into `earnings_power`, and reuses the shared cross-graph ids
`valuation_multiple` / `delivery_percentage` / `fii_holding` /
`dii_holding` / `take_rate` / `ebitda_margin` / `esop_cost` / `pat` /
`analyst_consensus` / `price_momentum` / `fno_positioning` /
`cost_of_capital` / `growth_quality` / `rule_of_40` /
`competitive_intensity` with `paytm-fintech-growth-prospects-domain.json` for
cross-graph comparison. Living `watch_next`. Reference material only;
tracked in git, an update is its own commit.

## orcl-net-read-evidence.json / paytm-net-read-evidence.json

Not graphs — scratch snapshot files mapping a company graph's
`watch_next.net_read` (nodes, and for Paytm also events) to binary
evidence (1 = node HIGH/elevated, 0 = LOW) for `scripts/factor_graph.py`.
Hand-judged, and go stale the moment the source graph's `watch_next` is
overwritten — regenerate at that point rather than trusting a dated one.
`orcl-net-read-evidence.json` (as_of 2026-09-19) leaves `founder_leadership`
unclamped (net read neutral); `paytm-net-read-evidence.json` (as_of
2026-09-16) additionally carries a `skipped` list. Not tracked as
reference material the way the graphs are — regenerate rather than hand-edit.

## Cross-graph reuse

Same convention as `../ontology/README.md`: a node imported from another
file gets `category: "external_plug"`, a definition that names the source
file, and a `determines`/`calibrates`/`gates` edge into whatever local
node needs it. Examples already in this directory: `paytm-fintech-growth-prospects-domain.json`
imports `accounting-fundamentals-domain.json`'s `fundamental_accounting_value`;
`hdfc-bank-growth-sentiment-domain.json` and `icici-bank-growth-prospects-domain.json`
import `fcnr_b_deposit` / `nonparticipating_bank_spillover` from
`../ontology/nri-deposit-reserve-route-domain.json`;
`indian-nbfc-sector-signal-domain.json` imports `nbfc_regulation` /
`scale_based_regulatory_framework` / `prompt_corrective_action_framework`
from `../ontology/india-macro-domain.json`;
`hindustan-copper-growth-prospects-domain.json` imports `metal_sector_prospect`
/ `sector_pe_rerating` / `lme_base_metal_prices` from
`indian-metal-sector-signal-domain.json` (a company graph plugging into a
sector graph — HINDCOPPER is a Nifty Metal constituent) and additionally
reuses `ev_grid_nonferrous_demand` / `inr_usd_rate_metal` /
`global_recession_risk` / `fii_dii_flows_metal` from it by id.
`oracle-growth-prospects-domain.json` imports `fed_funds_rate` /
`us_treasury_yields` / `corporate_credit_spreads` from
`../ontology/us-macro-domain.json` as `external_plug` nodes feeding
`cost_of_capital` and `interest_expense` (a company graph plugging into a
macro-regime graph — the debt-funded datacenter buildout makes ORCL
unusually rate-sensitive for a software name), and additionally imports
`ai_capex_cycle_trajectory` / `ai_capex_bubble_risk` / `circular_ai_financing`
from `../ontology/ai-capex-cycle-domain.json` as `external_plug` nodes —
`ai_capex_cycle_trajectory` (that graph's terminal node) feeds
`ai_compute_demand` / `enterprise_ai_adoption` as the demand backdrop, the
other two overhang `valuation_multiple` as sector de-rating forces. It
also reuses `ai_compute_demand` and `gpu_useful_life_assumption` from that
file by id (the lighter pattern below).

A second, lighter reuse pattern for when the concept is literally
identical rather than one graph importing a specific outcome node from
another: skip `external_plug` and just reuse the same node `id` verbatim, with
a definition tailored to that company and a short note in the
definition naming the source file. The `category` is not per-file: a
shared id carries the category of the graph that defines it (an
`../ontology/` graph first, then `accounting-fundamentals-domain.json`,
then a sector graph), so a merged view files the concept in one place.
`external_plug` is only for a real import whose definition starts
`External plug (<source>-domain.json).`.
`deepak-nitrite-growth-prospects-domain.json`, `anupam-rasayan-growth-prospects-domain.json`
and `tata-chemicals-growth-prospects-domain.json` all reuse `debt_to_equity`
/ `operating_cash_flow` / `return_on_capital_employed` from
`accounting-fundamentals-domain.json` this way (plus
`capex_execution_risk` from `indian-chemical-sector-signal-domain.json`
for the two chemicals names it applies to); `tata-chemicals-growth-prospects-domain.json`
also reuses `china_property_downturn` and `global_recession_risk`
directly from `deepak-nitrite-growth-prospects-domain.json` rather than
inventing its own equivalents. The payoff: `merge_graphs.py --trace <id>`
across the relevant files returns one combined node with every source's
variant definition plus the union of edges, instead of the same concept
sitting as disconnected, differently-named nodes per file. Reuse only
where the concept is genuinely the same thing -- e.g. Anupam Rasayan's
`acquisition_debt_leverage` (leverage stacked across several
near-simultaneous acquisitions) deliberately stayed its own id rather
than being folded into the generic `debt_to_equity` ratio.

Use `../scripts/merge_graphs.py` to read graphs together instead
of manually cross-referencing files -- `--validate` checks edge/relation
integrity across a set of files (pass this directory's files alongside
any `ontology/*.json` they import from) and conformance to
`../ontology/taxonomy.json`, the same canonical relation wordings, node
categories and edge signs the `ontology/` graphs use (see
`../ontology/README.md`); `--trace NODE_ID` shows every
edge touching a node across files, `--path FROM TO` finds the shortest
cross-graph edge path.

## Node authoring: definitions stay short, edges (and a `metric` field) carry the knowledge

A node's `definition` is a basic identification -- what the term means,
one or two sentences, no numbers or causal claims. Numeric evidence
(a growth rate, a threshold, a date) belongs on a `metric` attribute on
the node object instead of folding it into `definition`. Relationships
and mechanisms belong on `edges` (`relation` + `mechanism`), not in prose
-- that's what makes the graph queryable via `merge_graphs.py --trace` /
`--path` rather than requiring a human to read paragraphs. The same
discipline applies to `meta.frame`: a few sentences to orient (schema
type, what's distinctive vs sibling graphs, terminal-node identity), not
a restatement of the whole graph -- push detail into nodes/edges instead.
Existing nodes/frames written before this convention firmed up may still
run long; don't feel obligated to retrofit them, but new nodes and edits
should follow it.

## mongodb-growth-prospects-domain.json

Per-company graph (`mdb_stock_value` terminal) for **MongoDB (MDB,
NASDAQ)**, a usage-billed database vendor. Atlas growth is determined by
`new_workload_wins` x `consumption_per_workload` x `net_revenue_retention`.
It `re_rates` the multiple, with `ai_workload_capture` (vector search /
Voyage AI) as the AI-beneficiary lever. `hyperscaler_native_db_competition`
and `postgres_ecosystem_threat` are the standing overhangs.
`leadership_transition_risk` covers the 2026-09-28 CEO exit, when Desai left
for Meta and Ittycheria returned as interim CEO. Plugs into `ai-capex-cycle`,
`us-macro` (discount-rate channel only, since MongoDB is net cash) and
`accounting-fundamentals` (the SBC earnings-quality gap). Living
`watch_next`. Reference material only; tracked in git.

## cloudflare-growth-prospects-domain.json

Per-company graph (`net_stock_value` terminal) for **Cloudflare (NET,
NYSE)**, an edge-network, security and developer-platform vendor. Revenue
growth is driven by `large_customer_additions`, `net_revenue_retention` and
`remaining_performance_obligations`. `agentic_internet_demand` and
`ai_security_products` are the re-rating levers; `cost_of_capital`,
`platform_trust_incident_risk` and `hyperscaler_edge_security_competition`
are the standing overhangs. Created 2026-10-06 with the stock already up 126%
off its February low, so the valuation_multiple (~44x EV/FY26 revenue,
derived) is the highest-risk node. Plugs into `ai-capex-cycle`, `us-macro`
and `accounting-fundamentals`; reuses `earnings_power` / `valuation_multiple`
with the MDB graph. Living `watch_next`. Reference material only; tracked in git.

## edelweiss-ncd-offer-quality-domain.json

A **debt-instrument graph** (not an equity valuation graph) for Edelweiss
Financial Services' Sep-2026 public NCD issue (21st since 2020; Rs150cr
base + Rs150cr green shoe; CRISIL A+/Stable; 8.65-10.00% over 24/36/60/120
months). Terminal node `edelweiss_ncd_offer_quality` = `risk_adjusted_carry`
(coupon spread over `gsec_yield_level`) net of `default_risk`,
`secondary_liquidity_risk` and `holdco_structural_subordination`. The credit
arm reuses `accounting-fundamentals-domain.json` ids (`total_debt`,
`debt_to_equity`, `net_worth`, `net_income`, `interest_coverage_ratio`,
`equity_multiplier`, `return_on_equity`, `earnings_quality`,
`segment_reporting_transparency`) and imports `fundamental_accounting_value`
as an `external_plug` into `debt_servicing_capacity`; `gsec_yield_level`
plugs from `../ontology/large-cap-bank-domain.json` and `nbfc_regulation`
from `../ontology/india-macro-domain.json`. EFSL-specific nodes: CRISIL
downgrade triggers (`rating_downgrade_trigger`, `gearing_headroom` to 4.0x),
ARC/AMC profit concentration, `refinancing_dependence`, `security_cover`
(unverified). Living `watch_next` (issue close 2026-10-05, Q2 FY27 results,
CRISIL annual review). Nothing in the codebase consumes it; tracked in git,
an update needs its own commit.

## fico-growth-prospects-domain.json

Per-company graph for **Fair Isaac (FICO, NYSE)**, terminal `fico_stock_value`
(= `earnings_power` x `valuation_multiple`), created 2026-09-29 after the FHFA
unified-LLPA-grid announcement (~-22% pre-market). Financial-health side:
strong `free_cash_flow` and margin against a debt-funded `buyback_activity`
(`total_debt` ~$5.58B, `buyback_capital_destruction`). Growth side: Scores
growth is `mortgage_score_unit_price`-led (not volume) on the embedded
`scores_franchise`; the exposure is `fhfa_scoring_policy` ->
`vantagescore_share` -> price; `direct_license_program` (gated by
`gse_certification_direct_license`) is FICO's counter and `software_platform_arr`
the diversification. Plugs: `fundamental_accounting_value`, `fed_funds_rate`,
`us_treasury_yields`. Living `watch_next`. Sources for figures are the Q3 FY26
8-K and press; the graph carries no `nodes`/`edges` beyond those, so a refresh
touches `watch_next`/`meta.as_of` only.

## nifty50-index-signal-domain.json

An **index-level graph** (not a company or sector): the Nifty 50's price as
constituent EPS x a multiple set at the margin by foreign flow versus a
domestic-institutional cushion. Terminal node `nifty50_index_prospect`
(`index_earnings_delivery` x `index_pe_multiple`, net of
`index_crowding_risk`). Native nodes cover `dii_absorption_ratio`,
`fii_short_squeeze_risk`, `index_oversold_technical`, `index_breadth`,
`nifty_weight_concentration`, `put_call_hedging_bid` and
`expiry_derivatives_distortion` (participant OI collapses on expiry
sessions, so compare net positions, not day-on-day changes). Imports
`fii_equity_flows` / `domestic_dii_flows` / `india_vix` /
`india_equity_valuation` / `india_earnings_growth` / `earnings_revisions` /
`fii_index_futures_positioning` / `crude_oil_price` from
`fii-flows-domain.json`, `us_treasury_yields` / `inr_strength` from
`us-macro-domain.json`, `rbi_policy_rate` from `india-macro-domain.json`
and `mf_sip_flows` / `passive_index_flows` / `etf_creation_data` from `index-inflows-domain.json`
as `external_plug`. Living `watch_next` (regime, per-node reads) fed by the
participant-wise OI in `~/project-companion/data/fii_dii.db`; the sibling
same-day read is `../ontology/india-market-open-signal-domain.json`.
Nothing in the codebase consumes it.

## microsoft-growth-prospects-domain.json

The hyperscaler-and-seller sibling to the Oracle and Apple graphs, on the
same schema (`msft_stock_value` terminal). Maps **Microsoft (MSFT,
NASDAQ)**: demand is not the contested question (Azure +43% cc, commercial
`rpo_backlog` $678B), and the stock has already re-rated ~39% since the
2026-07-29 print. The contested variables are whether a ~$255-260B FY27
`capex_intensity` converts to cash (`free_cash_flow`, `depreciation_earnings_drag`),
how much of the backlog rests on OpenAI (`customer_concentration_risk`,
`openai_partnership_terms`, `openai_stake_value`), seat-based
`ai_agent_seat_cannibalization` against `m365_copilot_seats`, and a one-sided
`analyst_consensus`. Reuses `rpo_backlog`, `customer_concentration_risk`,
`openai_counterparty_creditworthiness`, `capex_intensity`, `free_cash_flow` and
the sentiment/valuation ids from the Oracle graph, and `hardware_bom_cost`
from the Apple graph (the shared memory-cost channel via `dram_contract_price`).
Imports the AI-capex-cycle terms from `../ontology/ai-capex-cycle-domain.json`,
`ai_bubble_verdict` from `ai-capex-bubble-domain.json` and the rate nodes from
`us-macro-domain.json` as `external_plug`. Living `watch_next` in the store
(print 2026-10-28, same day as FOMC). First pass from secondary sources;
the FY27 capex figure is unreconciled with older repo notes. Tracker config:
`stock_tracker/configs/msft.json`.

## cerebras-growth-prospects-domain.json

The inference-hardware sibling to the NVDA / AMD / Micron graphs, on the
same schema (`cbrs_stock_value` terminal). Maps **Cerebras Systems (CBRS,
NASDAQ)**, IPO'd 2026-05-14 at $185. Demand is not the contested question,
since $25.4B of RPO is signed, mostly the OpenAI 750 MW agreement. The
contested variables are `backlog_conversion` (gated by `datacenter_capex`
and power) and `customer_concentration` (MBZUAI/G42, now OpenAI), and
whether the `wafer_scale_engine`'s `inference_speed_moat` survives
`nvidia_competition` and `custom_silicon_share`. `gaap_core_revenue_gap`
carries the OpenAI purchase-vesting warrants booked as contra-revenue. It
imports `ai_capex_cycle_trajectory`, `ai_capex_bubble_risk`,
`inference_demand`, `model_lab_compute_commitments`,
`circular_ai_financing`, `counterparty_creditworthiness`,
`custom_silicon_share`, `token_price_deflation`, `datacenter_power_demand`
and `equity_issuance_ai` from `../ontology/ai-capex-cycle-domain.json` as
`external_plug`, and reuses `earnings_power` / `valuation_multiple` /
`customer_concentration` / `market_sentiment` / `price_momentum` by id.
Living `watch_next` (lock-up overhang, OpenAI exclusivity). Tracker config:
`stock_tracker/configs/cbrs.json`.

## mcx-growth-prospects-domain.json

A **company graph** for **Multi Commodity Exchange of India** (MCX.NS), the
commodity-derivatives exchange. Terminal node `mcx_stock_price`. Volume
(gold, silver and crude prices, commodity volatility and retail participation
-> bullion and energy turnover -> options/futures ADT) times fee yield
(`options_fee_take_rate`) gives revenue; operating leverage turns it into
EBITDA margin and net income. The multiple (`mcx_pe_multiple`) is pressed by
`earnings_cyclicality_risk`, a crowded long, a possible FII exit (unverified)
and NSE/BSE competition; `sebi_commodity_derivative_oversight` overhangs both
fee yield and volume. Reuses `revenue`, `ebitda_margin`, `operating_leverage`,
`tax_rate`, `net_income`, `contingent_liabilities` from
`accounting-fundamentals-domain.json` and `crude_oil_price` from the FII-flows
graph; `gold_price` and `silver_price` plug in from `gold-price-domain.json`
and `capital-outflow-destination-domain.json`. Distinctive node:
`margin_reporting_gap` (Q2 FY27 EBITDA margin 76.4% vs 77.87% across sources).
Figures are from secondary press, not MCX's filings. Tracker config:
`stock_tracker/configs/mcx.json`. Reference material only; tracked in git, an
update is its own commit.
