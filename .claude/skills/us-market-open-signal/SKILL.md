---
name: us-market-open-signal
description: Refresh ontology/us-market-open-signal-domain.json for today's US premarket -- what the Asia close, the live European session, index futures, yields and any 8:30am ET data print imply for the S&P 500 opening gap. Use when asked to "run the US open signal", "what's the US open look like", "us market open graph", or when invoked in the US premarket.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-10-04
---

# US market-open signal

Refreshes the `watch_next` of `ontology/us-market-open-signal-domain.json`
for **today's 9:30am ET open**. Terminal node `sp500_opening_gap`, plus
`intraday_data_reaction_drift` — how a premarket surprise keeps playing out
*after* the open, same session.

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

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh us-market-open-signal "US Open Signal run " 'us-open|premarket|spx'`

The pre-flight's vault list ends with the newest note; read it with `mac vault read`. The prior
`watch_next` row is still the starting point (`watch_next_store show`), so it must carry what a recall
would have found. Every row therefore keeps (a) unresolved open tests and data gaps under
`flags`, carried forward rather than dropped, and (b) a
`flags.prior_call_scored` entry: the previous session's call against that
session's **close** (yfinance `^GSPC` `^NDX` `^DJI` `^RUT`; open prints are
unsourced), with sign hit/miss and size. Also carry the SOX close against
its 200dma in `tech_semis_futures_beta`. If the prior row lacks these, score
and add them in this run. The run log still goes to the dated note
`US Open Signal run <date> premarket.md` (append a `##` section for a refresh),
not the archive.

Same-day footing: the `as_of` **expires at the next US session**. It is the
mirror image of `/india-market-open-signal` and shares its `external_plug`
node ids on purpose, so `merge_graphs.py --trace` can compare both graphs'
reads of the same rate/yield/dollar/crude backdrop — keep the ids identical.

## Numbers: query the store first, fetch only the gap

Load and query `graph_metrics.db` before any search for a level -- the
shared rules (plug nodes, FRED fallback, `record` for no-feed figures) are in
`docs/graph_run_protocol.md` §4:

```
mac graph_metrics load_us_macro     # funds rate, 2/10/30y, dollar, Brent, gold -- the shared plugs
mac graph_metrics load_us_open      # Nikkei/HSI/Kospi, DAX/Stoxx/FTSE, ES/NQ settled closes
```

- us-open stores **settled closes only**. Asia has closed by the US premarket, so
  today's Nikkei/HSI/Kospi close is stored. Europe and the index futures are
  still trading, so the loader never stores today's bar for them: the
  premarket futures level, the live European print and `vix_futures` are a
  search, then `record` with a **timestamped source** (e.g. `cme:ES 07:45ET`)
  so the pre- and post-8:30 levels are separate rows. Never substitute cash
  `^VIX` for `vix_futures`.
- Still search: Fed speak and the sector betas.
- **The 8:30 ET print: look in the stores before fetching.** (1) `mac graph_metrics get
  <node> [metric]` (e.g. `us_inflation`, `us_jobs_data`), then (2) the owner's
  watch_next, `uv run python -m stock_tracker.utils.watch_next_store show
  <owner>.json --brief | grep -i <print>` (`fed-rate-hike-signal-domain.json` for
  US data prints, `us-macro-domain.json` for shared series). Another run often
  read the print hours earlier and kept it only in its row, not the metric store
  (Nov PPI, 12-15: in the fed row at 19:08 IST, absent from `us_inflation`).
  Fetch only if both are empty, and say which store you checked. Quote a
  store-sourced print as "via <owner> row", not as read from the primary.
- `record` a no-feed figure with `--graph-file ontology/us-market-open-signal-domain.json`.

## The two gates, which run opposite ways

- `economic_data_release_timing` — a scheduled **8:30am ET** macro print
  (CPI, jobs, PCE, retail sales) lands a full hour **before** the open and
  transmits straight into today's gap. This is the structural contrast with
  the India graph, where an FOMC decision (2pm ET, mid-session) cannot reach
  the same session's open.
- `fomc_blackout_period` — a separate gate that **vetoes**
  `overnight_fed_speak` outright during the ~10-day pre-meeting blackout.
  Check the blackout window before treating a speaker headline as live
  input; during it, absence of Fed speak is the expected state, not a gap.

## Where each live node comes from

- `asian_equity_close` — settled Nikkei / Hang Seng / Kospi closes. These
  are routinely quoted at two different percentages by different wires;
  reconcile against the index level or flag it. **`load-us-open` writes
  intraday-stale rows for the same day's Asia closes** when it runs before
  the data provider settles them (2026-10-06: Nikkei 70,129.00 in the store
  against a true 70,683.98 close, HSI 24,226.90 against 24,280.56). Verify
  today's Asia row against the Yahoo `^N225` / `^HSI` quote pages before
  quoting it, and re-`record` the corrected figure under its own source.
- `european_equity_session` — still **live** when the US premarket is read,
  so an early-London snapshot is a snapshot: say so, and refresh near the
  open if the pass is early.
- `us_equity_futures` — the direct analog of GIFT Nifty; the level moves
  *through* a data print, so timestamp the quote and note which side of the
  8:30 print it is on.
- `premarket_economic_data_release` — prefer BEA / BLS / ADP primary releases
  over CNBC/Yahoo snippet figures; if only secondary, flag it.
- `us_treasury_yields`, `fed_funds_rate`, `us_dollar_index`,
  `crude_oil_price`, `gold_price` — `external_plug` from
  `ontology/us-macro-domain.json` (`us_treasury_yields` from
  `ontology/us-rates-fiscal-domain.json`); **read us-macro's `watch_next` first**, and
  `ontology/fed-rate-hike-signal-domain.json`'s for the hike odds, before
  spending a search on them. FRED / home.treasury.gov are the primaries.
  **Yahoo's `^TNX` / `^TYX` are stale-at-prior-close during the US
  premarket** — they restate yesterday's cash close, not a live level. On
  2026-10-06 they read 5.31/5.66 while the live premarket was 5.28/5.63;
  taking them as live would have inverted the pass's whole finding. For the
  live premarket yield use a dated morning-preview wire instead.
- `vix_futures` — **sourced from 2026-10-06 on**, after eight runs carrying
  cash VIX as a substitute. Barchart's
  `barchart.com/futures/quotes/VI*0/futures-prices` gives the full CFE curve
  (cash `VIY00` plus `VIV26`/`VIX26`/`VIZ26`… with change and prior settle)
  and renders in Safari where WebFetch returns nothing. CBOE's own
  `delayed_quotes/vx/quote_table` **explicitly prohibits automated
  extraction** and returns no data in-session — don't scrape it. Report the
  curve's *shape*, not just the front month: on 10-06 a calm cash 15.28
  against VIV26 17.18 (+12.4% contango) was the finding.
- `premarket_earnings_reaction` — also carries the **premarket single-stock
  news movers**, not only earnings: deals, guidance, regulator decisions
  (e.g. CMS Star Ratings), analyst and supply-chain reports. Read CNBC's dated
  "Stocks making the biggest moves premarket" piece
  (`cnbc.com/<yyyy>/<mm>/<dd>/stocks-making-the-biggest-moves-premarket-*`,
  URL carries the date), with stockanalysis.com/markets/premarket as the
  gainers/losers cross-check. Write the node as `{ticker: move% - cause}`
  for the 5-8 names that matter to the index (mega-caps, the AI/semis
  complex, any sector cluster moving together), then say which sector beta
  node each cluster feeds (AI/chips -> `tech_semis_futures_beta`, telecom/
  towers/insurers -> a named sector read) and whether it is already in the
  futures level or will gap the open on its own. Premarket %s are thin-volume
  and move by the open: timestamp them. Small-cap +50% gainers are noise for
  this graph. Date-check the article: aggregator pages carry the prior day's
  movers (2026-10-09: Haemonetics/Wolfspeed were 10-08's).
- Sector betas — `tech_semis_futures_beta` (Nasdaq beta to the Asian chip
  supply chain, the reverse-direction analog of the India graph's
  `it_sector_open_beta`), `energy_sector_premarket_beta`,
  `rate_sensitive_sector_premarket`. A split tape (Dow at a low, Nasdaq
  green) is a sector-rotation read, not a muted-gap read.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- implied S&P 500 gap, ES/NQ futures, Asia close, European session, 2y/10y yields, VIX, and any 8:30 ET print with its surprise. No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the up and down drivers by node id, the edge sign and mechanism, the two gates and which way each runs, and the verdict with the falsifier. End with the verdict and the falsifier.

## Traps to avoid

Barchart/Investing "morning preview" pieces resurface across years with no
visible date. Date every item against its primary report before it enters
`watch_next` — a different-year preview was caught and discarded on the
2026-09-30 pass.

A *dated* morning preview is the opposite case and is the cheapest good
source for this graph: `investrade.com/morning-preview-<month>-<dd>-<yyyy>/`
carries the premarket futures, the live 10y/30y, oil, gold, FX, the Asia and
Europe levels **and the day's economic calendar with ET times**, all in one
fetch. Fetch it first, then Yahoo `/markets/` for the quote grid.

`finance.yahoo.com/markets/` is the best single page for the grid: open it
with `mac browser open --new-window https://finance.yahoo.com/markets/`, then
`mac browser read --expect-host finance.yahoo.com text` (WebFetch returns
nothing, and the mode is required). Follow `/safari-tab-check`: if you reuse
your own Yahoo tab, `mac browser navigate --expect-host finance.yahoo.com <url>`. One read gives S&P/Dow/Nasdaq/Russell
futures, the 10y/30y/5y yields, VIX, gold, silver, copper, Brent/WTI, DXY,
USD/JPY and the Americas/Europe/Asia index tables (Kospi included). Its
10y/30y are undated quotes, so they corroborate yfinance but are not a dated
wire.

Some wire permalinks re-serve different content under one URL. The
swissinfo "Markets Wrap" link that search surfaced for 2026-10-06 returned
the September 17 wrap. Check the date *inside* the article, not the one the
search result implies.
