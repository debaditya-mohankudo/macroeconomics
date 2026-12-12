---
name: weekly-india-signal
description: Run the weekly India equity signal -- read last week's Brent, FII and DII positioning, Nifty Bank, Nifty IT, the AI-rotation trade and the rupee through ontology/weekly-india-signal-domain.json, and judge whether the week's move was cash-backed, broad and externally supported. Use when asked to "run the weekly India signal", "weekly-india-signal", "how was the Indian market this week", or on a weekend after the Friday NSE close.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *), Bash(mac time now), Bash(uv run python -m stock_tracker.utils.fii_dii *)
updated: 2026-12-05
---

# Weekly India signal

Refreshes the `watch_next` of `ontology/weekly-india-signal-domain.json`.
Terminal node `india_weekly_signal`: was the week's move backed by cash flow,
breadth and the outside world, and which way does it lean into next week. The
week is **Mon-Fri, the last five NSE sessions** (resolve holidays through
`stock_tracker/utils/trading_calendar.py`). The `as_of` expires at the next
weekly run.

## Skip rules (check before anything else)

- **Weekends only.** Read the day from `mac time now` (IST, returns
  the weekday name), not from memory. If it is not Saturday or Sunday, stop and say so; do
  not run on a weekday, even if asked for "this week".
- **One run per week.** If a run already exists for the week just ended, stop
  and report the saved verdict. Read the graph's own status line:
  `uv run python scripts/merge_graphs.py ontology/weekly-india-signal-domain.json --plug-status | head -1`
  prints `(as_of/updated: <date>)`. If that date is after the Friday just
  closed, the week is done. For the Mon-Fri dates and the verdict, use
  `watch_next_store show weekly-india-signal-domain.json` (its `session`
  field); the vault note `Market/weekly-india-signal/<Mon date> to <Fri date>
  India Weekly Signal.md` is the backup check.

Read `docs/graph_run_card.md` first -- pre-flight, sourcing discipline,
`watch_next` authoring rules, close-out. This file is only what is specific to
this graph.

## Pre-flight (already run)

The output below covers the card's §0, §0.5 (the question) and §1 steps 1-3
and 5, plus freshness. Don't rerun those commands unless a step says FAILED
or `_omitted` names something you need. Still yours: scoring the prior
falsifier (§0.5), the live plug owners' reads (a DEAD owner is not a source),
the loaders and `series`, calendar `--full` notes, and deleting any reminder
marked DELETE. Memory hits are names only (`mac memory get <name>`) and
freshness lists only stale rows.
The plug-status header answers the one-run-per-week rule. `show` for
`triggers_scored` and `session` when needed. The note list only reaches back 7 days.

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh weekly-india-signal "weekly-india-signal/" 'weekly-india|weekly' --plug-heads`

## Where the graph reads from

The graph is mostly plugs. Read the owner's `watch_next` before searching the
web for any of these (`show <owner>.json --brief`):

- `india-market-open-signal-domain.json` -- `fii_dii_cash_flow_today`,
  `fii_dii_flow_trend`, `fii_derivative_positioning`, `it_sector_open_beta`,
  `bank_rate_sensitivity`. Its five daily passes are the week's day-by-day
  record; take the daily FII/DII, VIX and sector index moves from there.
- `fii-flows-domain.json` -- `domestic_dii_flows`, `fii_equity_flows`,
  `ai_trade_rotation`, `india_vix`.
- `us-macro-domain.json` -- `crude_oil_price`, `inr_strength`,
  `us_treasury_yields`, `global_risk_sentiment`.
- `ai-capex-cycle-domain.json` -- not a plug, but its latest `watch_next` is the
  source for `ai_hardware_weekly_move` and `ai_funding_stress_weekly`.

## The seven checks

| check | nodes | how to pull |
|---|---|---|
| Brent | `brent_weekly_move` | `mac graph_metrics get crude_oil_price`. yfinance `BZ=F` is unreliable for Brent: cross-check the Brent-WTI spread before accepting a weekly change. |
| FII | `fii_weekly_cash_net`, `fii_weekly_futures_net_change`, `foreign_conviction_weekly` | `uv run python -m stock_tracker.utils.fii_dii refresh`, then `... fii_dii oi --days 6` for Friday-to-Friday futures (table `participant_oi`, `client_type`, `fut_idx_long`/`fut_idx_short`). Cash: `sqlite3 ~/project-companion/data/fii_dii.db "select sum(fii_net), sum(dii_net) from fii_dii_daily where date_iso between '<Mon>' and '<Fri>'"`. |
| DII | `dii_weekly_cash_net`, `fii_dii_flow_trend` | Same query. Sum FII+DII per day before claiming absorption; the ratio is DII buy / FII sell on days FII sold. |
| Banking | `nifty_bank_weekly_return`, `bank_results_print` | Friday close vs prior Friday close from NSE's daily `https://nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv` (primary; `curl -A "Mozilla/5.0"`; also holds Midcap/Smallcap 100, India VIX, P/E), yfinance `^NSEBANK` as secondary. Search bank results by exact date. |
| IT | `nifty_it_weekly_return`, `it_results_print` | Same as Banking, `^CNXIT` for the secondary. |
| AI rotation | `ai_hardware_weekly_move`, `ai_funding_stress_weekly` | `mac graph_metrics load_ai_capex` for SOX, then the ai-capex `watch_next` for credit stress; KOSPI via Google Finance `KOSPI:KRX`. |
| Rupee | `usd_inr_weekly_move` | Yahoo `INR=X` history in Safari, or yfinance. Single-source: say so and compare with the RBI reference rate. |

## Traps

- **Results after Friday's close are next week's catalyst, not this week's
  cause.** The big banks often report on a Saturday. Put them in
  `bank_results_print` as `after_close` and do not score them against the week.
- **FII+DII, not FII alone.** A positive FII day can be a hand-off from DII
  (FII+DII still negative). Check `fii_dii_flow_trend` before calling it a turn.
- **A rally with FII cash negative is derivatives-led.** Split `participant_oi`
  by participant and by index vs stock futures; `fii_weekly_futures_net_change`
  `masks` `fii_weekly_cash_net`. Cover the -230k line before calling a squeeze.
- **Discount expiry-day prints.** Nifty weeklies expire on Tuesdays; verify the
  `XpryDt` in the bhavcopy. A holiday shifts it.
- **Sector reads are inferred.** NSE cash has no sector split. The sector on an
  FII-buy day is the index that moved, labelled inferred. The NSDL FPI sector
  file is the primary and is often blocked by its firewall.
- **Rotation into India is a claim with a test.** It must show as FII cash
  buying. `fii_weekly_cash_net` `contradicts` `ai_trade_rotation` when cash is
  negative during an AI-hardware sell-off.
- **A stronger rupee is not a plain positive.** It eases oil and lifts foreign
  dollar returns, but trims IT margins in translation; read it against the IT
  print before crediting it.
- **Keep the week's figures out of the graph.** Numbers go in `watch_next.net_read`
  node-keyed, with a `source` per node.

## watch_next shape

`regime` (one paragraph: the conclusion and what falsifies it), `net_read.nodes`
(node-keyed, every key a real node id, each with `read` and `source`),
`net_read.verdict` (constructive / mixed / defensive), `triggers` (dated tests
for the next week, each naming its node), `flags` (data-quality facts). Write it
with `watch_next_store put weekly-india-signal-domain.json <file>`.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- the week's Brent move, FII and DII cash net, Nifty, Nifty Bank, Nifty IT, the AI-rotation trade, and USD/INR (each with the week's change). No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the seven checks by node id (cash-backed, broad, externally supported), the edge sign and mechanism, whether the reads agree with the edge signs, and the verdict. End with the verdict and the falsifier.

## Close-out

Validate, then log the run to the vault, not memory: write
`Market/weekly-india-signal/<Mon date> to <Fri date> India Weekly Signal.md`
with `mac vault write` (card §4 step 4), with frontmatter tags. Put dated catalysts for the coming week on the
`market-watch` calendar. Commit only if nodes, edges or meta changed.

## Update the dashboard artifact (every run)

Artifact "India weekly signal": slug `773eb665-13ce-4b54-92b2-b691942030fc`,
<https://claude.ai/artifact/Fj3VGXvWb6t2JmWEYFonR9>. After the `put` and the vault note:

1. Add the week's row to `dashboards/weekly-india/runs.csv`
   (`week` = Monday, `end`, `verdict` = Constructive / Mixed / Defensive, `summary` = one line, no commas).
2. `uv run python scripts/weekly_india_dashboard.py <scratch dir> <Fri date>:<USD/INR close>`
   writes `weekly.csv` and `triggers.csv`; copy `runs.csv` beside them. A blank cell in the
   newest week is a missing feed: fix it before uploading. FRED lags the rupee, so pass the
   close for every week it has not posted.
3. Upload the three CSVs with `upload_asset`, then `db_get` and `db_write` `update` each
   `datasets/{weekly,runs,triggers}`: new `source.url` and `updated.at` (`ifVersion` required).
4. Page changes only: edit `dashboards/weekly-india/index.html` and write it to `files/index.html`
   in the artifact. The flows chart's block-deal note is static text: drop or update it.

Tell the user the dashboard was updated, with the link. If the artifact tools are not available,
say the dashboard was not updated.
