---
name: gold-price-action
description: Refresh ontology/gold-price-action-domain.json -- why gold is moving and what state its trend is in (rates-and-real-yield leg vs cross-asset deleveraging vs failed haven), read off settled GC=F bars, real yields, the dollar, CFTC COMEX positioning, ETF holdings and central-bank buying. Use when asked "why is gold falling", "run the gold price action graph", "gold at the lows", "refresh the gold read", or after a CPI/FOMC print, a break of a round number, or a COT release.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-12-24
---

# Gold price action

Refreshes the `watch_next` of `ontology/gold-price-action-domain.json`
(terminal `gold_trend_state`). It reads the PATH of gold, not physical
demand; that is `gold-price-domain.json`. For the gold/silver ratio and a
Monte Carlo band use `/gold-silver-correlation` instead.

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
The row below is the prior row; never load the full body. One load covers what it clips or omits:
`uv run python -m stock_tracker.utils.watch_next_store show gold-price-action-domain.json --keys regime,net_read.verdict,tile,plain`
(`regime` holds the falsifier to score; `tile` and `plain` are rewritten every run). It prints
`_row`, the row number to patch onto. A clipped read is `net_read.nodes.<id>`, a clipped flag
`flags.<key>`; `history gold-price-action-domain.json --node <id>` gives one node's past reads.
`_unchecked` lists reads the last run carried without looking: treat them as old, not as current.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh gold-price-action GOLD_PRICE_ACTION 'gold|metals'`

## First question: which regime broke it

`gold_selloff_driver_regime` decides the read. Settle it on **settled bars**
(`GC=F`, `SI=F`, `^TNX`, `DX-Y.NYB`, `TIP`, `^SOX`, `BTC-USD`, `CL=F` from
yfinance), never a pre-US-session broker article (10-31 called a
deleveraging break "rates" from one).

| Break-day tell | Regime |
|---|---|
| Real yield and 10y FALL, equities/SOX/BTC fall, dollar flat | deleveraging (10-22, 10-30) |
| Real yield and 10y RISE, dollar rises, hike odds up, equities calm | rates leg (11-10 to 11-17) |
| Gold up with VIX | haven working; the opposite is `safe_haven_bid` suppressed |

Then split the rise in the nominal yield: `DFII10` (real) vs `T10YIE`
(breakeven). All real = rates regime; breakevens up too = inflation scare.

## Numbers

**Look in the stores before fetching anything.** For every macro print (PPI, CPI,
PCE, jobs, retail sales, hike odds): (1) `mac graph_metrics get <node> [metric]`
(e.g. `us_inflation`, `us_jobs_data`, `fed_funds_rate`), then (2) the owner's
watch_next, `uv run python -m stock_tracker.utils.watch_next_store show
<owner>.json --brief | grep -i <print>` (`fed-rate-hike-signal-domain.json` for
US data prints, `us-macro-domain.json` for shared series). Another run often
read the print hours earlier and kept it only in its row, not the metric store
(Nov PPI, 12-15: in the fed row at 19:08 IST, absent from `us_inflation`; this
skill flagged it "not read"). Fetch only if both are empty, and say which
store you checked. Quote a store-sourced print as "via <owner> row", not as read
from the primary.

- Real yield, breakeven, 10y: FRED `DFII10`, `T10YIE`, `DGS10` via
  `curl -s -m 20 "https://fred.stlouisfed.org/graph/fredgraph.csv?id=<ID>" | tail -5`.
  **No `&cosd=`**: FRED answers 403 to it since 2026-12-19.
  **Bare curl only: never `-A "Mozilla/5.0"`.** FRED stalls browser User-Agents
  (2026-11-06; repeated 2026-11-18, two empty reads before the bare curl worked).
  Details in `docs/graph_run_protocol.md` §4. The newest session is usually
  not posted yet and bond-holiday days are blank: say so, don't fill them.
  `us_real_interest_rate` is owned by us-macro; `mac graph_metrics load_us_macro`.
- Trend: 50d/200d, Wilder RSI(14) and drawdown from the 2026 high (5,318 on
  1-29) computed from daily GC=F closes; `yfinance` closes differ from spot by
  ~$15-20, and aggregators by ~$8. State which.
- **COT (`comex_futures_positioning`, `speculative_net_long_unwind`)**: run
  `mac graph_metrics load_cot` (newest posted report; `--weeks N` backfills);
  `mac graph_metrics get comex_futures_positioning noncomm_net` reads the series.
  By hand instead: parse the primary file, futures-only non-commercial net = long minus short, from
  `cftc.gov/sites/default/files/files/dea/cotarchives/2026/futures/deacmxlf<MMDDYY>.htm`
  (follow the 301). Since 2026-12-16 it comes out twice a week at 15:30 ET: Wednesday
  with Monday's data, Friday with Wednesday's (before that, Friday with Tuesday's).
  Holidays shift it; dates are at `cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm`.
  Date every change by its as-of dates: report-to-report is now 2-5 days, not a week. Look under
  `GOLD - COMMODITY EXCHANGE INC.`, not Micro Gold. The as-of date precedes
  the price move you are explaining: if the break is after it, say the unwind
  is not yet in the data (11-10 net +190k was read against a break on 11-12).
  Series so far: +186,450 (10-27), +179,548 (11-03), +190,107 (11-10).
- `gold_etf_holding_overhang`: WGC "Gold ETF Flows" monthly report (~5th).
  Oct 2026: +US$2.7bn, record 4,275t, North America -US$512m. Tonnage, not
  GLD price, is the evidence.
- `structural_floor_demand`: PBoC monthly reserves (~7th). Sources disagree by
  a tonne or two; only a primary or WGC print counts.
- CME margins: a break is not a margin call. Since Jan 2026 gold/silver margins
  are a percent of notional, so a price fall does not raise dollar margin.
  Check the CME advisory list in Safari before citing one; a search negative
  is weaker than reading the list, and says so in `flags`.
- Hike odds: owned by `/fed-rate-hike-odds`. Quote its row, don't re-derive. Load only the parts used, not the owner's `--brief`:
  `show fed-rate-hike-signal-domain.json --keys as_of,net_read.verdict,net_read.nodes.fed_hike_probability`;
  for the dollar, `show dxy-rise-signal-domain.json --keys as_of,verdict,net_read.nodes.us_dollar_index`.

## Traps

- `BZ=F` jumps on the contract roll; use `CL=F` for the clean oil move.
- The same news is dated differently across Kitco pieces (CPI 11-10 vs 11-11,
  PPI on a Saturday). Date against the calendar and the day's gold bar.
- A broker-quoted "settle" can be the prior day's (a $4,000.50 "11-12 settle"
  was 11-11). Use the GC=F bar.
- Silver moves ~2x gold (vol ratio 2.08x, 30d corr 0.87): don't read a silver
  drop as a separate signal.
- Gold is trend-down in this regime: round numbers (4,000, 3,899) are lines to
  watch, not floors. A stabilisation signal needs a weekly close back above
  4,000 with the 10y under ~4.90.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- settled GC=F bar (date, close, 1d/1w change), 10y real yield, DXY, CFTC COMEX net positioning, ETF holdings change, and central-bank buying (latest release). No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- which regime broke the trend (rates/real-yield leg, cross-asset deleveraging, failed haven) by node id, the edge sign and mechanism, whether the reads agree with the edge signs, and the trend state. End with the verdict and the falsifier.

## Close-out specifics

**Write a patch, not a full body** (this replaces the card's §3 `put` line; the rest of §3
holds): `uv run python -m stock_tracker.utils.watch_next_store put gold-price-action-domain.json
<scratch file> --patch --base <_row>`. The file holds:

- `updated`, `as_of`, `session`, `vault`: always.
- `checked`: every node you looked at and left as it was (`[]` if none). Never list one you did
  not look at; the command prints those as NOT CHECKED, and the summary names them.
- `net_read.nodes` and `flags`: only the entries that changed; `null` deletes one (a resolved
  flag). `flags.prior_call_scored` changes every run. Changed `net_read.verdict` and
  `net_read.cross_read` go in too: the `carried forward` list does not show those two.
- `regime`, `tile`, `plain`: replaced whole, so send each one complete if it changed. Check the
  printed `carried forward` list: anything there still states the prior run's numbers.

If it refuses because another run wrote in between, `show ... --since <_row>` and redo.

Put the next COT (Wednesday or Friday 15:30 ET = Thursday or Saturday 02:00 IST; 01:00 IST during US
daylight time), FOMC minutes and the next CPI/PCE print on `market-watch`, each with the baseline number and the test in the notes.
Resolve the prior row's falsifier explicitly. A watch_next-only run commits
nothing.

## Dashboard (every run)

The page is a plain-language read, no numbers (user, 2026-11-20: "too many numbers, we need the
perspective"). Send a top-level `plain` object in the patch (not a second `put`): `scale` (5 words, bottoming
to falling hard), `level` (index), `headline`, `story` (3 sentences), `signals` [[name, tag, one
sentence, {numbers}]] (the dict becomes hidden `data-*` attributes on that row, never shown), `data` (page-level numbers, same way) with tag in Pushing down / Holding up / Supporting / No clear read, `better`, `worse`,
`next`. After the `put`, run `PYTHONPATH=. uv run python scripts/fill_plain_dashboard.py gold`, call Artifact
`action=read` on the URL below (an unread republish is refused; never resend refused content unchanged) and publish
`dashboards/plain/gold.html` with Artifact `url=https://claude.ai/artifact/EJvwemxyMFGv2J3oCDES8q`.
Template: `dashboards/plain/templates/page.tmpl`, shared with ai-capex, dxy and fed; tags and scale are a closed set in `ONT` in the script (vault copy in `Artifacts/Gold Price Action Dashboard/`).
