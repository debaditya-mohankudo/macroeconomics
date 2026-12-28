# Data capture: FII/DII and classifier log

Moved verbatim from `CLAUDE.md` (task:667e773d) so it is read on demand, not loaded every session.

## FII/DII daily capture

`stock_tracker/utils/fii_dii.py` stores NSE's daily FII/DII cash-market
flows in `~/project-companion/data/fii_dii.db` (`fii_dii_daily`, Rs crore).
NSE's `fiidiiTradeReact` endpoint returns only the latest session, so a day
that isn't fetched is lost unless backfilled -- Groww's FII/DII page keeps
about 20 sessions (Daily tab; its Monthly tab gives monthly totals). Run
`uv run python -m stock_tracker.utils.fii_dii refresh` after ~18:00 IST;
`monthly` prints totals with a `sessions` count (a low count means a
partial month). `fii_dii_monthly` (same DB, keyed `YYYY-MM`, written via
`upsert_monthly()`) holds source-reported monthly totals -- Groww's Monthly
tab -- as a cross-check on the daily sums and a fallback for months whose
daily rows can't be backfilled; Aug 2026's daily rows reproduce its total
exactly. Upstox's FII/DII page (`upstox.com/fii-dii-data/`) lists about 21
sessions of daily rows, more than Groww's Daily tab; its fifth column,
headed "DII Net purchase", is really DII gross buy. Exchange cash excludes the primary-market issues and
blocks that NSDL's FPI series counts, so the two disagree. There is no
scheduler; capture is manual. Feeds `ontology/index-inflows-domain.json`'s
`investor_matrix`. `oi [YYYY-MM-DD ...|--days N]` captures NSE's
participant-wise F&O open interest (Client/DII/FII/Pro, contracts) into
`participant_oi` in the same DB; that archive keeps history, so gaps can
be backfilled any time. `capture` reads the option chain open in Safari
(nseindia.in/option-chain) via osascript and stores it; `chain snap.json` stores an intraday option-chain
snapshot (raw Safari page-table cells, parsed per strike) into
`option_chain_snap`, and `walls [SNAP_TS]` prints its top call/put OI
strikes -- keep strike-level chain data there, and only the read in a
graph's `watch_next`. The live chain has no history; an unsaved snapshot
is lost.

## Classifier decision log

`classify_announcements` writes one `classifier_decisions` row per
classification decision (inserted / duplicate / needs_review / invalid, with
labels + confidence; empty `human_override` / `price_ret_1d` / `price_ret_5d`
for later calibration) to `~/project-companion/data/mcp_tool_log.db`
(`stock_tracker/utils/tool_logging.py` only opens it). Generic per-call tool
auditing is not done in this repo -- the claude-hooks PostToolUse log covers
it; the old `mcp_tool_calls` table (momentum_* tool history through 2026-09-21) is
left in the DB but no longer written. The session agent supplies the labels;
the tool validates them, gates on confidence, inserts via `news_tools`, and
never marks needs_review URLs seen.


## Paper trades (gold and silver ETFs)

`stock_tracker/utils/paper_trades.py` paper-trades GOLDBEES and SILVERBEES from
2026-12-28 (buy at a session's first price, +1% net target, 3% stop, notional
pot, no broker code) against buy and hold, into
`~/project-companion/data/paper_trades.db`. launchd job `com.deb.paper-trades`
runs it on weekdays at 16:15 and 20:15 IST; log in
`~/Library/Logs/paper-trades.log`. A run logs every completed session still
missing, so a missed day catches up within about 58 days.
`uv run python -m stock_tracker.utils.paper_trades report` prints the results.

## Physical silver (India)

`stock_tracker/utils/silver_physical.py` stores the IBJA 999 silver rate (AM and
PM, before 3% GST) and the Goodreturns retail rate, both Rs per kg, in
`~/project-companion/data/silver_physical.db`. No ETF or futures price is used.
launchd job `com.deb.silver-physical` runs it on weekdays at 09:15, 13:15, 19:15,
21:15 and 22:45 IST (silver moves most from about 18:30 to 22:30 IST in winter, an
hour earlier in the US summer); log in `~/Library/Logs/silver-physical.log`. It sends a Mac
notification only when an IBJA print is 2% or more from the one before, when
the retail gap is 2 points or more from where it last alerted, or when a source
fails twice in a row. IBJA's page carries history, so a missed day catches up;
the retail rate does not. A Mac that is off or a job that is unloaded sends
nothing: `uv run python -m stock_tracker.utils.silver_physical report` prints
the last run and the recent prices. Augmont's digital silver price is stored
beside them for reference only: it never alerts, its page is undated, and it
does not say whether GST is included. MMTC-PAMP's 999.9 rate (before GST, dated,
a week of history) has a drop alarm: a notification and a sound played 4 times
when it is 6% or more below its highest since the alarm was set. The alarm is
set again at the new price each time it goes off; the report prints its level.
The site refuses plain requests, so it is read through `mac browser`.
