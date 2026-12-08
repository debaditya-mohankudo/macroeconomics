---
name: nifty-kospi-pair-lens
description: Read the Nifty vs KOSPI pair through foreign flows -- is a long-Nifty / short-KOSPI (or the mirror) spread being set up or unwound by FIIs? Runs `mac kospi pair` / `pair_history` (stock_tracker/utils/nifty_kospi_pair.py: spread, FII Nifty futures short, Brent, SOX, Korean foreign cash/futures flows, SK hynix foreign holding) and scores the entry and exit checklist. Use when asked "run the pair lens", "nifty vs kospi pair", "any FII pair-trade signal", "is the Nifty/KOSPI spread done", or after an oil or chip shock moves one market and not the other.
user-invocable: true
updated: 2026-11-07
---

# Nifty vs KOSPI pair lens

A read, not an order. It asks one question: are foreign investors pushing the
two indices apart (or back together), and is the force behind each leg still
there?

## Why the pair exists

The two legs answer to different switches, so they can move in opposite
directions on the same days:

| Leg | Main driver | Gauge | Fuel |
|---|---|---|---|
| Nifty | Oil. Brent above ~$105-110 builds an FII short in Nifty futures (rupee, inflation, current account); oil relief releases it | Brent; FII net Nifty index futures (participant OI) | The FII short. Covering is forced buying, so it is finite |
| KOSPI | Memory chips. Samsung + SK hynix are ~46% of KOSPI market cap | SOX, Micron; foreign KOSPI cash flow; SK hynix foreign holding % | Foreign stock selling. Foreigners are not short KOSPI futures, so there is no squeeze on the way up |

First episode (2026-10-30 -> 11-06): Nifty +8.6%, KOSPI -11.7%, a 5-day spread
of +20.3 points (z ~2.9 against the past year). The trigger dates are worked
out in the vault note below; oil set off the Nifty leg, the post-midterm chip
rout set off the KOSPI leg, and some money rotated from Korea into India.

## Steps

1. Recall first: `mac memory search "pair trade nifty kospi"`
   (`fii-pair-trade-nifty-kospi-nov-2026`, `oil-is-fii-short-switch-india`,
   `kospi-foreign-flows-exit-not-squeeze-nov-2026`) and read the vault note's
   "Pair-trade lens" section:
   `mac vault read "Market/Flows & Regime/FII-DII Flows/FOREIGN_FLOWS_NIFTY_VS_KOSPI_2026-11-06.md"`.

2. Make sure participant OI is current. The script reads the last row of
   `participant_oi` in `~/project-companion/data/fii_dii.db`; if it is behind
   the last NSE session, run `/fii-dii-flow-outlook`'s capture first (after
   ~18:00 IST), or say the Nifty-leg read is stale.

3. Run the read through the `mac kospi` verbs (cli-graph; each returns JSON):
   ```
   mac kospi pair                      # today's readings + entry/exit checklist
   mac kospi pair_history --sessions 22   # the checklist replayed per session
   mac kospi flows --days 10           # KRX foreign/inst/retail cash + foreign KOSPI 200 futures
   mac kospi hold --code 000660        # SK hynix foreign holding % (005930 = Samsung)
   mac kospi index --days 10           # KOSPI closes
   mac kospi backfill --days 31        # cache missing sessions into fii_dii.db
   ```
   For a readable table, run the module directly:
   `uv run python -m stock_tracker.utils.nifty_kospi_pair pair` (or `history --sessions 22`).
   Korea data is cached in `fii_dii.db` (`krx_investor_flow`, `krx_foreign_hold`);
   only missing sessions are fetched.

4. Report in this order:
   - **Spread:** 5d and 20d Nifty% minus KOSPI%, and the 5d z-score. |z| > 2 is
     a stretched spread.
   - **Entry checklist** (long Nifty / short KOSPI), each with its number.
   - **Exit checklist**, each with its number.
   - **Read:** which leg still has fuel. For the Nifty leg that is the
     covered % of the FII short (from its trough); for the KOSPI leg it is
     whether foreign cash selling is still running.
   - **Capital preservation:** be conservative. Say
     plainly when the spread is stretched and the next move is more likely a
     narrowing; never present the pair as a trade to put on with leverage.

5. Save: append a dated `##` section to the vault note above (or a new
   `NIFTY_KOSPI_PAIR_<YYYY-MM-DD>.md` in the same folder if the episode is
   new), and update the memory `fii-pair-trade-nifty-kospi-nov-2026` with
   the `add-memory` skill when a threshold or rule changes (it keeps `related`, links and the
   body intact on an update; include `skill-nifty-kospi-pair-lens` in the tags so the memory is
   injected whenever this skill runs).

## The checklist (thresholds at the top of stock_tracker/utils/nifty_kospi_pair.py)

**Entry, long Nifty / short KOSPI**

- `fii_heavily_short_nifty`: deepest FII net Nifty futures in the last 10 sessions <= -250k.
- `brent_drop_5d`: Brent down 10% or more over 5 sessions.
- `foreign_selling_kospi_cash_5d`: foreign KOSPI cash flow negative over the window.
- `foreign_not_selling_kospi_futures_5d`: foreign KOSPI 200 futures flow >= 0 (no short to squeeze the short leg).
- `sox_selloff_5d`: SOX down 5% or more over 5 sessions.

**Exit / reversal**

- `nifty_short_fuel_spent`: FII net >= -50k.
- `brent_rearmed`: Brent above $105.
- `india_vix_rising_with_rally`: India VIX +10% in 5 sessions while the Nifty rose (an early warning, not an exit by itself).
- `foreign_buys_kospi_on_down_day`: foreigners net buy KOSPI stock on a session the index fell. The first sign of a KOSPI floor.
- `hynix_foreign_hold_stopped_falling`: SK hynix foreign holding % today >= 3 sessions ago.
- `sox_recovering`: SOX 5% or more above its 10-session low.

**The mirror (long KOSPI / short Nifty)** is the exit list read as an entry:
Brent re-arming the FII short while chips recover and foreigners turn KOSPI
buyers. It has not been observed yet; flag it if 3+ exit conditions fire
together, but do not score it as a tested setup.

## Sources and traps

- Korea flows: Naver mobile API (`m.stock.naver.com/api/index/{KOSPI|FUT}/trend?bizdate=YYYYMMDD`,
  `/api/stock/000660/trend?pageSize=N`). Units are 100m KRW (10,000 = 1 trn KRW).
  KRX's own data portal returned "Access Denied" on 2026-11-07. Naver has
  flows only, not foreign open interest, so "foreigners are not short KOSPI
  futures" rests on cumulative flows since 2026-03-16.
- Session dates: KRX and NSE holidays differ. `spread_stats` uses only dates
  both indices traded; the Korea flow dates follow `^KS11`.
- `participant_oi` history starts 2026-08-25, so the FII trough and covered %
  are measured from that date, not all-time.
- yfinance `BZ=F` gets revised after the fact; quote Brent as a range when a
  threshold is close.
- SOX for date D closes (05:00/06:00 KST) before Seoul's next open, so a SOX
  move reaches the KOSPI one session later. The 5-session windows overlap
  enough for the checklist, but for a single day compare SOX on D with KOSPI
  on D+1, and read `/kospi-open-signal` for the next-day gap.
- Replay (`pair_history`) cuts every series at the KOSPI session date, but a
  US close (SOX) on the same calendar date settles after Seoul's close, so the
  replay sees SOX a few hours early. Fine for a 5-session window, not for a
  single-day call.
- Two episodes so far, both in the 2026-10-07..11-06 replay: (1) 10-13..10-16,
  spread +15 to +20 (z up to 3.1), KOSPI-led chip sell-off with the Nifty flat
  and Brent still above $105; it reverted to -6 by 10-29 as the KOSPI bounced.
  (2) 11-04..11-06, spread +11 to +20 (z 2.9), both legs firing (entry 5/5).
  A z near 3 has reverted within about two weeks once. Still too few to call
  a rule; a longer `participant_oi` history (NSE archive) is needed for a backtest.
