---
name: fii-dii-flow-outlook
description: Capture the day's FII/DII cash and participant F&O open interest, then refresh ontology/fii-flows-domain.json (the odds of foreign buying in Indian equity) and index-inflows-domain.json's investor_matrix (who bought how much, and into which tier/sector). Use when asked "run the FII/DII flow outlook", "what are FIIs doing", "fii flows graph", "update the investor matrix", or after ~18:00 IST on an NSE session.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(mac schedule *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-10-04
---

# FII/DII flow outlook

One run over two graphs plus the local capture:

- `ontology/fii-flows-domain.json` — the odds of foreign portfolio buying in
  Indian listed equity: push factors (global cost of capital, risk
  appetite), the EM-allocation scaler, India pull factors, valuation,
  microstructure. `watch_next`: regime / net_read / `green_lights_now` /
  `red_flags_now` / triggers / source.
- `ontology/index-inflows-domain.json` — where the money lands:
  `cap_tier_inflow_leadership` and `sector_inflow_leadership`, and the
  `investor_matrix` (one row per investor cohort, keyed to its graph node).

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

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh fii-flows,index-inflows "FII-DII Report_" 'fii|dii|flows' --schedule=fii-dii-flow-outlook`

## Numbers: query the store first, fetch only the gap

Load and query `graph_metrics.db` before any search for a level -- the
shared rules (plug nodes, FRED fallback, `record` for no-feed figures) are in
`docs/graph_run_protocol.md` §4:

```
mac graph_metrics load_us_macro     # funds rate, 2/10/30y, dollar, Brent, gold -- the shared plugs
mac graph_metrics load_fii_flows    # fii_dii.db remapped onto this graph's nodes + India VIX
```

- `load-fii-flows` copies the capture below into `ontology/fii-flows-domain.json`
  on this graph's own node ids -- cash to `fii_equity_flows` /
  `domestic_dii_flows`, participant OI to `fii_index_futures_positioning`,
  plus `india_vix`. It reads `fii_dii.db`, so **run step 1 first**; the store
  adds queryability, not capture. The india-open graph keeps its own copy
  (`load-flows`).
- No feed: NSDL FPI, AMFI, the index-inflows tier/sector split -- these stay
  searches (`record` them if a later run should read them). The release-driven
  AMFI/NSDL refresh of `index-inflows-domain.json` is `/index-inflows`; this
  skill only refreshes the investor matrix's exchange-cash rows.
- `record` a no-feed figure with `--graph-file ontology/fii-flows-domain.json`.

## 1. Capture before you read (this is the only irreversible step)

NSE's `fiidiiTradeReact` endpoint returns **only the latest session** — a
day not fetched is lost unless backfilled. Run after ~18:00 IST:

```
uv run python -m stock_tracker.utils.fii_dii refresh      # fii_dii_daily, Rs crore
uv run python -m stock_tracker.utils.fii_dii oi --days 5  # participant_oi (Client/DII/FII/Pro)
uv run python -m stock_tracker.utils.fii_dii monthly      # totals + a sessions count
```

- `monthly`'s `sessions` count is the completeness check — a low count means
  a partial month, not a small month.
- Gaps: Upstox (`upstox.com/fii-dii-data/`) carries ~21 daily sessions,
  Groww's Daily tab ~20 — backfill from there, but **never for same-day**
  (Upstox lags a session). Groww's Monthly tab feeds `fii_dii_monthly` via
  `upsert_monthly()` as a cross-check on the daily sums.
- The participant-OI archive keeps history, so OI gaps backfill any time.

## 2. The three series that disagree on purpose

Do not reconcile these into one number — say which view a figure is from:

- **Exchange cash** (NSE / `fii_dii_daily`) — secondary-market only.
- **NSDL FPI** — includes primary-market issues and block deals, so it can
  show net *buying* in a month exchange cash shows as net selling, by tens
  of thousands of crore. NSDL is also the fortnightly **sector** split.
- **Participant-wise F&O OI** — positioning, not flow. An index-futures net
  short alongside a large stock-futures net long is partly a hedged
  long-stocks/short-index book, so it is **not purely directional**; say so.

## 3. Reading the graphs

- `fii-flows`: the push side's two channels — the **expected Fed path** and
  the **level of yields** — can move opposite ways. Decompose the long end
  into real rate vs `us_term_premium` (FRED `DGS10`/`DFII10`/`T10YIE`, NY Fed
  ACM; plugged from `us-macro-domain.json`); a long-end rise that is term
  premium means a hike repricing bought Indian equities nothing. Within-EM rotation sits on the
  allocation scaler: `china_allocation_shift` and `ai_trade_rotation` (India
  as the non-AI market — an AI-trade unwind diverts EM money *toward*
  India), with `ai_borrowing` plugged from `us-macro-domain.json`.
  `fii_index_futures_positioning` is the derivatives leg, fed from
  `participant_oi`.
- The **DII cushion** is the standing frame: sum FII+DII per day before
  claiming a streak, and discount a DII print on an index-rejig effective
  date or a near-month expiry (worse when both fall on one day).
- `index-inflows`: no source publishes inflow per index, so tier and sector
  nodes are **inferred**, and active category flow alone understates large
  caps (`meta.how_to_read.caveat`). AMFI's monthly report
  (`portal.amfiindia.com`, read the Excel directly) is category-level; the
  by-index split would need per-scheme AUM or NSE ETF creation data. Keep
  the standing `gaps` entries rather than quietly dropping them (unmeasured
  nodes, weight-not-flow proxies, unreconciled SIP totals).
- `index-inflows`'s `investor_matrix` is **read across a row, not down the
  column** — sources differ by row and are not additive.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- the day's FII and DII cash net (₹ cr, with date), FII index-futures and options OI by participant, FII long/short ratio, and the investor_matrix rows by tier/sector. No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the buy and sell drivers by node id, the edge sign and mechanism, the three series that disagree on purpose and which one you trust, and whether the reads agree with the edge signs. End with the verdict and the falsifier.

## 4. Cadence and the schedule

The job `fii-dii-daily` (daily after the NSE session) is listed by the
pre-flight's Schedule step. It never starts a run: ask the user first. The
capture is the part that cannot be recovered later. Close-out, after the
vault note is written and the day's capture is stored:
`mac schedule done --result "<one line: what was refreshed or found>" fii-dii-daily`.
A run that stopped early never calls `done`, so the job stays due. The `watch_next` refresh is
worthwhile daily on the flows graph and monthly on `index-inflows` (AMFI
releases ~the 10th, NSDL fortnightly).
