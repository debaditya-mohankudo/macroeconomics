---
name: dxy-rise-odds-signals
description: Refresh ontology/dxy-rise-signal-domain.json -- the odds the US dollar index (DXY) rises over the next ~month, read off the rate differential (Fed vs ECB vs BoJ), US growth lead, haven and funding-stress flow, foreign demand for US assets and speculative positioning. Use when asked "what are the odds the dollar goes up/down", "DXY outlook", "run the dxy signal", or around an NFP/CPI print, an FOMC/ECB/BoJ meeting, or a dollar-moving geopolitical shock.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/dxy_preflight.sh *), Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-12-28
---

# DXY rise odds

Refreshes the `watch_next` of `ontology/dxy-rise-signal-domain.json`. Terminal
node `dxy_rise_probability` -- P(DXY higher in ~1 month than today). "Odds of
it getting lower" is the complement, less the flat band.

## The gate comes first (task:7cb25fbc)

`scripts/dxy_gate.py` has already compared live inputs with the last completed
run; its result heads the pre-flight output below.

- `unchanged`: answer from `last_read` in a few lines (the odds, the falsifier,
  the next date, the live DXY), say nothing moved since that run, and **stop**. Read
  nothing else; no `watch_next` row, vault note or calendar entry.

- `incomplete`: nothing else moved, but an input in `errors` failed. Run
  `scripts/dxy_preflight.sh` once more. Still incomplete: report `last_read`,
  name what is unknown and stop. Never call it unchanged.

- `open` or `GATE FAILED`: do the full run below. `reasons` says what to look at first.

If the user asked for a full run, or for something `last_read` does not answer, run
`scripts/dxy_preflight.sh --force` and continue below.

Blind spots: PPI, retail sales, claims, GDPNow, TIC, auctions, PCE and basis or credit stress
open the gate only through prices or odds.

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
The row below is the prior row; never load the full body. For what `_omitted` lists, load only that part:
`uv run python -m stock_tracker.utils.watch_next_store show dxy-rise-signal-domain.json --keys next,verdict`
(resolving the prior call needs those two; `tile,plain` before rewriting them; a clipped
read is `net_read.nodes.<id>`). It prints `_row`, the row number to patch onto. `history
dxy-rise-signal-domain.json --node <id>` gives one node's past reads. `_unchecked` lists
reads the last run carried without looking: treat them as old, not as current.

!`${CLAUDE_PROJECT_DIR}/scripts/dxy_preflight.sh`

## Structure to read it through

DXY is 57.6% EUR, 13.6% JPY (`dxy_basket_composition`), so the dollar is mostly
the ECB and BoJ read as much as the Fed read. Write the run as two columns,
`dollar_up_signals` vs `dollar_down_offsets` (`meta.how_to_read`), and give the
verdict as which column moved.

Three traps, each of which has already flipped a read:

1. **Already priced.** A Dec hike at ~80% is in the price; only the move
   against the priced path moves the dollar. Quote the priced odds and the
   change since the last run, not the level.
2. **Haven vs liquidation.** The dollar fell with gold, yields and equities on
   10-22 and 10-30 (AI-trade liquidation). Classify the shock (`safe_haven_demand`
   vs a US-led risk-off) before leaning on a haven bid.
3. **EUR/USD and USD/JPY are one signal.** Do not count a falling euro and a
   rising USD/JPY as two confirmations of a rising DXY.

## Numbers: plugs first, fetch only the gap

Plug owners hold the live prints; read them before any search:

```
uv run python -m stock_tracker.utils.watch_next_store show fed-rate-hike-signal-domain.json --keys as_of,regime,net_read
mac graph_metrics load_us_macro     # funds rate, 2/10/30y, real 10y, dollar, Brent, gold
mac graph_metrics get us_dollar_index
```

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

- `fed_hike_probability`, `fed_communication`: Fed graph `watch_next`.
- `ecb_policy_decision`, `eur_usd`: `ecb-policy-domain.json` `watch_next`, same `--keys`.
- `boj_hike_probability`, `usd_jpy`: `boj-policy-domain.json` `watch_next`, same `--keys`.
- `us_treasury_yields`, `us_real_interest_rate`, `crude_oil_price`,
  `gold_price`, `us_fiscal_deficit`: us-macro store copy.
- DXY has two feeds that disagree (store 101.31 vs Yahoo history 101.87 for
  11-03). Store both with `confidence='contested'` and say so in `flags`.

No feed (search once, `record` with `--graph-file ontology/dxy-rise-signal-domain.json`):

| node | source | cadence |
|---|---|---|
| `cftc_usd_positioning` | CFTC IMM futures-only COT (EUR, JPY, GBP, CAD, CHF net) | Wed (data as of Mon) and Fri (data as of Wed), 15:30 ET |
| `dollar_funding_stress` | EUR/USD and USD/JPY 3M cross-currency basis (implied, see below), FRED funding gauges | daily |
| `us_dollar_demand_for_treasuries` | TIC (monthly, ~18th), Treasury auction bid-to-cover and indirect share | per auction |
| `ex_us_growth_surprise` | euro-area flash PMI, German Ifo / ZEW, Japan Tankan | monthly |
| `us_growth_exceptionalism` | GDPNow vs consensus, US vs euro-area PMI gap | weekly |

Dated source for each print (primary over wire); quote each source with its own
timestamp, never one blended number.

### Cross-currency basis (`dollar_funding_stress`)

No free feed quotes the xccy swap itself, so back it out of covered interest
parity. It is the check that decides trap 2: in a selloff, a widening basis is
a dollar shortage, and the dollar rises even while US yields fall.

1. **Forward points**: WebFetch `investing.com/currencies/eur-usd-forward-rates`
   and `.../usd-jpy-forward-rates` (3M bid/ask, spot). The forward stamp
   (e.g. 18:00) carries no time zone and differs from the spot stamp; note both.
2. **Overnight rates**: `€STR` from the ECB API, primary:
   `curl -s "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT?lastNObservations=3&format=csvdata"`
   (parse `TIME_PERIOD`, `OBS_VALUE` with `csv.DictReader`; the column
   positions shift). SOFR / EFFR via `curl fredgraph.csv?id=SOFR`. TONA was not
   findable by search on 11-05; the BoJ policy rate is the proxy, so say so.
3. **3M OIS inputs** = overnight rate plus the priced hike for the part of the
   3M window after the meeting (USD: SOFR + hike odds x 25bp x w;
   w = share of the window after the meeting, (92 - days to the decision) / 92).
   These are estimates, so compute a grid (+-5bp on each leg) and report the
   range, not one number.
4. **Basis** (bp, negative = premium paid for dollars):
   EUR: `((1+r_usd*t)*S/F - 1)/t - r_eur`, t = 92/360.
   JPY: `((1+r_usd*t)*F/S - 1)/(92/365) - r_jpy`, F = S + points/100.
5. **FRED gauges alongside** (`curl fredgraph.csv`): SOFR-EFFR, SOFR99,
   RPONTSYD (standing repo), DCPF3M - DTB3 (spikes at month-end, ignore those),
   SWPT (Fed swap lines, weekly). They lag a session.
6. `record` each as its own metric on `dollar_funding_stress`, `secondary`
   for the CIP estimates, `primary` for FRED.

Stress lines: JPY basis below ~-40bp, EUR below ~-25bp, SOFR99 above
~SOFR+20bp, CP-bill above 30bp outside month-end, or swap-line usage jumping
from ~$0.2bn. The 2026-11-05 baseline (AI-chip selloff day): EUR ~+6bp
(range -6..+17), JPY ~-15bp (-3..-27), SOFR-EFFR +6bp, CP-bill +7bp, swap
lines $156M. No stress.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- DXY level and 1m change, Fed/ECB/BoJ policy rates and 2y spreads, EURUSD and USDJPY, cross-currency basis, CFTC speculative positioning, and any data print (NFP/CPI) with its surprise. No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the rise and fall columns by node id, the edge sign and mechanism (rate differential, haven flow, funding stress, foreign demand, positioning), whether the reads agree with the edge signs, and the odds read. End with the verdict and the falsifier.

## Close-out specifics

- **Falsifier levels:** when the falsifier changes, send the whole top-level `gate_levels`
  in the patch, e.g. `{"dxy": ["<", 105.0], "usd_jpy": ["<", 158.0], "fed_jan": ["<", 70]}`.
  The gate tests these. Finish the `put` within 3 hours of the gate, or the run does not
  become the next reference. When the gate says `EVENTS ran out` or a market closed, update
  the constants in `scripts/dxy_gate.py`.

- **Write a patch, not a full body** (this replaces the card's §3 `put` line; the
  rest of §3 holds): `uv run python -m stock_tracker.utils.watch_next_store put
  dxy-rise-signal-domain.json <scratch file> --patch --base <_row>`. The file holds:
  - `updated`, `as_of`, `session`, `vault`: always.
  - `checked`: every node you looked at and left as it was. Never list one you did not
    look at; the command prints those as NOT CHECKED, and the summary names them.
  - `net_read.nodes` and `flags`: only the entries that changed; `null` deletes one
    (a resolved flag). A changed `net_read.verdict` goes in too.
  - `events`: this run's event only. The store puts it in front and keeps the newest 5.
  - `regime`, `verdict`, `next`, `tile`, `tile_funding`, `plain`: replaced whole, so send
    each one complete if it changed. Check the printed `carried forward` list: anything
    there still states the prior run's numbers.
  If it refuses because another run wrote in between, `show ... --since <_row>` and redo.
- Tile fields: set top-level `tile_funding` in the watch_next row (one line: JPY/EUR basis vs lines, FRED clear or not); the Market Signals Mac app shows it on the DXY tile.
  Also set a top-level `tile` object (shape in `dashboards/market-signals/templates/README.md`: dir, arrow, label, big, chg, bar, stats, watch, meta) for the app's tile. The app reads the row itself: nothing to publish.
- Resolve the prior run's call explicitly ("11-05 lean-lower resolved: DXY
  101.5 -> X on 11-12") -- that is what makes `flags` history worth keeping.
- Calendar (`market-watch`): NFP, CPI, FOMC / ECB / BoJ dates and the next
  COT release (Wednesday or Friday), each with its node in the notes.
- Vault: `Market/Macro/DXY_OUTLOOK_<YYYY-MM-DD>.md`, one note per day; a later
  pass appends a `##` section (card step 0). Not memory.
- Reminder: the standing test is "did the priced Fed path move against the
  ECB / BoJ path", not "did DXY move".
