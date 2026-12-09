---
name: kospi-open-signal
description: Refresh ontology/kospi-open-signal-domain.json for today's KRX open -- what last night's US close, the KOSPI 200 night futures, EWY, US chip stocks, the won and foreign flows imply for the KOSPI opening gap. Use when asked to "run the Kospi open signal", "what's the Kospi open look like", "korea market open graph", or on a Korean market morning before 09:00 KST (05:30 IST).
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *)
updated: 2026-11-06
---

# KOSPI market-open signal

Refreshes the `watch_next` of `ontology/kospi-open-signal-domain.json` for
**today's KRX open** (09:00 KST = 05:30 IST). Terminal node
`kospi_opening_gap`.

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

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh kospi-open-signal "Kospi Open Signal_" 'kospi|korea'`

Same-day footing: the `as_of` **expires at the next KRX session**. A first
pass around 08:00-08:30 KST is pre-auction; a second pass after ~08:50 KST
reads the auction and should say which fields it replaced and which it carried.

## Session clock (KST; IST = KST - 3:30)

| time (KST) | what | graph node |
|---|---|---|
| 18:00-06:00 | KOSPI 200 night futures session | `kospi200_night_futures` |
| ~03:00-04:00 | FOMC statement (2pm ET), inside the night session | `fed_funds_rate` |
| 05:00 / 06:00 | US cash close (US summer / winter time) | `us_overnight_equity_close` |
| 06:00-08:30 | only ES/NQ still trade | `us_equity_futures` |
| 08:30-09:00 | pre-open single-price auction | `krx_pre_open_auction` |
| 09:00 | open; Tokyo opens at the same moment, so Japan is **not** a lead | `kospi_opening_gap` |

Unlike NSE there is no FOMC timing gate: the decision is priced before the
open.

## The gap arithmetic

- **Two independent gauges.** (1) Night futures: % change against the
  future's **own day-session close**, not the KOSPI 200 spot close (that
  adds the basis, `kospi200_futures_basis`). (2) EWY residual:
  `EWY % (USD) + USD/KRW % = won-terms move`, minus KOSPI's own same-day %
  (the part already traded in Seoul). State both, then the central call.
  When they agree within ~1pp, that is the confidence. When they split,
  take the level from the night future and say so.
- **KOSPI 200 is not KOSPI.** The night future prices KOSPI 200; the
  composite has a bit less chip weight. On a chip-led night, shade the
  composite gap slightly smaller than the futures gap.
- **After 06:00 KST the night future is frozen.** Add ES/NQ drift since
  06:00 KST as its own line, or wait for the auction.
- **Auction:** take only the indicative from ~08:50 KST on. Once settled
  it outranks both gauges.
- **Heavyweight news:** Samsung's preliminary quarterly results arrive
  before the open in early Jan/Apr/Jul/Oct. Check `mac calendar list_events
  --calendar market-watch YESTERDAY TODAY` and the KOSPI top-10 news.
  Anything after 06:00 KST is `weight x stock gap` on its own line
  (`heavyweight_results_gap`). Read the Samsung Electronics and SK hynix
  weights from KRX before sizing; the graph's "about a third" is an
  assumption.

## Never block the main flow waiting for a timed read

No `sleep`/`until` loop in the main session for the 08:50 KST NXT/auction read
or the 09:00 open. Give the PASS 1 call now, then schedule each later read in
its own kitty tab and write PASS 2 from the `--out` file when it notifies:

```
mac kitty schedule --at HH:MM --title "<read>" --cwd <repo> \
    --out <scratchpad>/<read>.txt --notify-to <claude tab from `mac kitty tabs`> \
    --close-on-done "uv run python <scratchpad>/<read>.py"
```

`--at` is local IST (08:49 KST = 05:19; 09:01 KST = 05:31). Same rule as
`/india-market-open-signal`.

## Where each live node comes from

- `kospi200_night_futures`, after-hours US chips, ES/NQ, USD/KRW:
  `https://www.stockhub.kr/en/night` (KIS feed). Use `/safari-tab-check`:
  `mac browser open <url> --new-window`, `mac browser read text --expect-host
  stockhub.kr`, `mac browser close_tab --expect-host stockhub.kr`.
- `us_overnight_equity_close`, `us_equity_futures`, `tech_semis_futures_beta`:
  read `/us-market-open-signal`'s and `/india-market-open-signal`'s
  `watch_next` first (`merge_graphs.py --plug-status
  ontology/kospi-open-signal-domain.json`), then yfinance (`^IXIC`, `^GSPC`,
  `^SOX`, `MU`, `NVDA`) for the close.
- `ewy_overnight_residual`: yfinance `EWY`, `KRW=X`, `^KS11`.
- `foreign_net_flow_korea`: `mac kospi flows --days 5` (fetches any missing
  session from Naver into fii_dii.db), then `mac graph_metrics load_krx_flows`
  copies it onto this node: `foreign_net` / `inst_net` / `retail_net` (KOSPI
  cash) and `fut_*` (KOSPI 200 futures), in 100m KRW (10,000 = 1 trn KRW),
  plus `foreign_streak` (signed run of same-sign foreign cash sessions; -6 =
  sixth straight net-sell day). Read the trend with `mac graph_metrics get
  foreign_net_flow_korea foreign_streak`. The Korean press (JoongAng
  Daily, Yonhap) only as a cross-check; outlets differ by measurement time.
- `hyperscaler_capex`, `hbm_price`, `china_compute_decoupling`: the
  `/ai-capex-cycle-n-bubble` graphs' `watch_next`. Only news moves them overnight.
- `market_stabilization_backstop`: search FSC / MOEF / NPS statements dated
  today before the open.

## Traps seen

- stockhub's SK hynix ADR line showed "+49.73%" against a stale reference
  (2026-11-06). Check every stockhub reference price against the actual
  prior close.
- yfinance CME Nikkei futures read -9.5% against a -1.8% cash Nikkei on
  2026-11-06. Do not use them as an Asia gauge.
- `retail_credit_leverage` amplifying a second-day gap down is untested.
  Score it on the first day it applies (2026-11-06: the second day after
  -5.3%).

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- implied KOSPI gap, KOSPI 200 night futures, EWY, US chip stocks (SOX), USD/KRW, and foreign net flows (each dated, KST/IST). No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the up and down drivers by node id, the edge sign and mechanism, the gap arithmetic check, and the verdict with the falsifier. End with the verdict and the falsifier.

## Scoring

Score the prior call in `prior_session_outcome`: the open print against the
central and range, and which gauge was closer. Vault note:
`Market/Flows & Regime/Kospi Open Signal/Kospi Open Signal_<YYYY-MM-DD>.md`.
Keep one note per day; a later pass appends a `##` section.
