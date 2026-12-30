---
name: india-market-open-signal
description: Refresh ontology/india-market-open-signal-domain.json for today's NSE pre-open -- what last night's US close, Asia, crude, the rupee, FII/DII cash and the F&O tape imply for the Nifty opening gap. Use when asked to "run the India open signal", "what's the Nifty open look like", "india market open graph", or when invoked on a market morning before 09:15 IST.
user-invocable: true
allowed-tools: Bash(${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh *), Bash(mac vault_log *), Bash(mac memory search *), Bash(mac graph_metrics *), Bash(mac calendar list_events *), Bash(mac reminders list *), Bash(uv run python -m stock_tracker.utils.watch_next_store *), Bash(uv run python scripts/merge_graphs.py *), Bash(uv run python ${CLAUDE_PROJECT_DIR}/scripts/overnight_headlines.py*)
updated: 2026-12-15
---

# India market-open signal

Refreshes the `watch_next` of `ontology/india-market-open-signal-domain.json`
for **today's NSE open**. **The question: where does Nifty cash open today,
and in what range?** The central level is GIFT-implied cash (the gap
arithmetic below) plus a term per heavyweight results gap; the Kospi and
Taiwan reads only lean the range. Terminal node `nifty_opening_gap`; on a
live global rate-decision day the decision lands after NSE hours, so its
effect belongs to `post_decision_reaction_gap` (the *next* session) via the
`fomc_decision_timing` gate.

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

!`${CLAUDE_PROJECT_DIR}/scripts/graph_preflight.sh india-market-open-signal "India Open Signal_" 'india-open|nifty|gift'`

!`uv run python ${CLAUDE_PROJECT_DIR}/scripts/overnight_headlines.py`

Same-day footing: the `as_of` **expires at the next session**. A second pass
later the same morning is normal and should say which fields it replaced and
which are carried.

## Headlines first, then the arithmetic

Read the headline block above before writing any call. It searches no topic,
so it can show what nobody was looking for. Any item that could move the whole
index (trade, tariff, war, policy, regulator, election) gets opened and named
in `regime`.

**An unexplained GIFT premium is a question, not noise.** When GIFT-implied
cash sits more than ~0.3% from where the other reads point, find the cause
(rerun `scripts/overnight_headlines.py`, then an **extended** WebSearch or the
DuckDuckGo news page) before discounting it. A standard-mode search that finds
nothing is not evidence of no news. Precedent: 2026-12-15, the US-India interim
trade deal.

## The gap arithmetic — get this right or the call inverts

- **GIFT is a futures quote.** `implied cash open = GIFT − domestic basis`,
  where the basis is `ClsPric − UndrlygPric` for the same expiry from the
  UDiFF bhavcopy (`FinInstrmTp 'IDF'`). Comparing GIFT with the Nifty
  **cash** close double-counts the carry — that error has inverted a call. `nifty_futures_basis` `determines` the gap with a
  **negative** sign and `calibrates` `gift_nifty`; `meta.how_to_read.basis_check`
  says so.
- **Live GIFT from the venue**, not a brokerage wire (wires quote the prior
  overnight level and frame it against cash):
  `https://www.nseix.com/get-quotes/derivatives?symbol=NIFTY&instrumenttype=Ind&expiry=<DD-Mon-YYYY>&optiontype=-&strikeprice=-&inst=Index%20Futures`
  via `mac browser open --new-window <url>` then
  `mac browser read --expect-host nseix.com text` (curl/WebFetch are blocked;
  follow `/safari-tab-check` and close the tab with
  `mac browser close_tab --expect-host nseix.com`).
  The nseix ticker strip is **cash** Nifty, not GIFT.
- **The nseix `expiry=` must be the exact GIFT expiry date** (`23-Nov-2026`,
  not the last-Tuesday guess `24-Nov-2026`); a wrong date returns "no matching
  records", which reads like a closed session.
- **Pre-open auction (09:00-09:08):** the nseix header strip shows NSE's
  indicative equilibrium for cash Nifty. It swung 70 points inside the order-entry
  window on 2026-10-30 (23,042 at 09:03, 22,970 at 09:07). Take only the
  09:08+ matched value; it bounds the open and outranks a thin (<4k) GIFT.
- **Never carry a pre-expiry basis into post-expiry arithmetic** — the
  contract rolls and the premium resets.
- **Decay a basis carried across a multi-day gap.** The bhavcopy basis is
  carry to expiry, which shrinks with calendar days, not sessions. Before
  subtracting it, scale it: `basis × (days_to_expiry_now / days_to_expiry_then)`.
  On 2026-10-05 a 108-point Oct-27 basis carried across a 4-day gap (10-02
  holiday + weekend) put implied cash ~25 points under the real open.
  Decayed to ~91, it lands within ~8.
- **Expiry day:** do not read `buildup_label` / futures price+OI change as
  positioning at all; the settling contract converges to cash mechanically.
  Nifty weeklies expire **Tuesdays** — verify from the bhavcopy's `XpryDt`
  values (the `market-watch` expiry events were corrected to Tuesdays,
  holiday-shifted, on 2026-10-04 -- trust the bhavcopy over the calendar).

## Where each live node comes from

**Database first, live fetch second.** The FII/DII capture (the
`fii-dii-flow-outlook` skill, ~18:00 IST) usually stored the prior session
already, and NSE/nseix return 403 / Access Denied to scripted fetches. Before
any `fii_dii refresh` / `fii_dii oi` or Safari pull, read the store:
`sqlite3 -header ~/project-companion/data/fii_dii.db "select * from fii_dii_daily order by date_iso desc limit 4; select * from participant_oi where client_type='FII' order by date_iso desc limit 3;"`
and `mac graph_metrics get nifty_futures_basis` / `get option_chain_positioning pcr_oi`
(newest row = newest bhavcopy loaded). If the newest `date_iso` is the prior
NSE session, use it and cite the DB; fetch live only for a missing date. A 403
on a live fetch is not "data unavailable" until the DB has been checked.

- `us_overnight_equity_close`, `us_treasury_yields`, `us_dollar_index`,
  `crude_oil_price`, `gold_price`, `global_risk_sentiment`,
  `em_capital_flows` — `external_plug` from `ontology/us-macro-domain.json`
  (`us_treasury_yields` and `us_term_premium` from
  `ontology/us-rates-fiscal-domain.json`)
  (plus `boj_policy_rate` from `ontology/boj-policy-domain.json`, the yen /
  carry channel): **read their `watch_next` first**, and
  `/us-market-open-signal`'s if that ran.
  Keep the index split (Dow vs Nasdaq) — it decides whether transmission
  favours `it_sector_open_beta` or `bank_rate_sensitivity`.
- `fii_dii_cash_flow_today`, `fii_dii_flow_trend` —
  `uv run python -m stock_tracker.utils.fii_dii refresh` (NSE
  `fiidiiTradeReact`, primary). Do **not** scrape 5paisa/Kotak/Upstox for
  same-day. Sum FII+DII per day before claiming a streak, and discount a
  DII print on an index-rejig effective date.
- `fii_derivative_positioning` — `... fii_dii oi [--days N]` →
  `participant_oi` (Client/DII/FII/Pro contracts).
- `nifty_futures_basis`, `option_chain_positioning` — the UDiFF F&O
  bhavcopy, `IDF` / `IDO`; loadable via
  `mac graph_metrics load_bhavcopy <csv>`. These two plus
  `fii_derivative_positioning` are **one position read three ways** — say so
  in `cross_read`, don't stack them as confirmations.
- `nifty_price_structure` — traded levels (support/resistance, sequence of
  tops, position vs key DMAs, RSI). Deliberately separate from
  `option_chain_positioning`: when a chart level and a written-OI level name
  the same number (max pain, biggest call wall *and* chart resistance), that
  agreement **is** a real second confirmation.
- `event_volatility_premium` / `vix_complacency` — India VIX. A VIX *fall*
  on a third straight down day into expiry is complacency, not relief.
- `adr_parity` hint (user preference): INFY, IBN, HDB, RDY, WIT and the INDA
  ETF vs the NSE close via yfinance — ADRs trade after NSE hours, so they
  show the US-session bid for Indian names. Use day-over-day moves only for
  WIT and RDY (structural discount). Note it as a hint in `flags` unless a
  node backs it.

## Range leans: Kospi and Taiwan

Both are live same-morning reads: the Kospi opens at 05:30 IST, and at the
09:15 open TWSE (06:30-11:00 IST) is ~2h45m into its session. Fill
`kospi_rotation_read` (it feeds the `ai_trade_rotation` plug from
`fii-flows-domain.json`) and `taiwan_rotation_read` before writing the call.

**The rule for both: a lean on the range, never a gap term.** They move FII
flow and confirm GIFT; they do not enter the GIFT arithmetic, and GIFT or the
ADRs may already price the same US semis night. State each in `regime`
("AI rotation: tailwind / headwind / neutral", "Taiwan: risk-off /
AI-specific / risk-on / neutral") and say which end of the range it leans to.

### Kospi: AI-rotation tailwind / headwind

- **Kospi gap:** stockhub night future, then the EWY residual, then the NXT
  pre-market tape after 08:00 KST (see `/kospi-open-signal`). Also note
  EWY / SMH vs INDA on the US night.
- **KRX foreign net:** `mac graph_metrics load_krx_flows`, then
  `krx_investor_flow` in `fii_dii.db` (KOSPI cash; units are 100m KRW).
  Count the streak.
- **Read:** chips down and KRX foreigners selling is a **tailwind** for the
  Nifty (money rotating out of AI hardware toward India). Chips bid and
  KRX foreigners buying is a **headwind**.

Evidence: 10-26 to 11-06, the Kospi fell 8.8% (foreigners -11.2tn KRW) while
the Nifty rose 10.75% (FII +Rs 53.7k cr). Vault:
`FOREIGN_FLOWS_NIFTY_VS_KOSPI_2026-11-06`. The India leg was led by oil and
FII short covering, so the rotation was an accelerant there. The edge to
`nifty_opening_gap` is low confidence until it is scored. First test
2026-11-09: EWY +4.1% on 11-06 after the Kospi's -6.0% close (headwind lean).

### Taiwan: co-movement first, rotation second

Mostly the US semis night that GIFT already holds.

- **TAIEX move:** yfinance `^TWII` (or EWT on the US night). Note KOSPI and
  Nikkei beside it; Taiwan is a confirmation, not a driver.
- **DXY first:** the prior NY-session DXY change decides the reading.
- **Read (Nifty gap / close, 2021-2026 daily test, Bank Nifty tracks Nifty
  within 0.08%, so no separate Bank Nifty leg):**

| TAIEX | DXY (prior NY) | n | Nifty gap | Up-days | Reading |
|---|---|---|---|---|---|
| <= -1% | up > 0.2% | 91 | -0.65% | 27% | macro risk-off, India follows |
| <= -1% | flat/down | 113 | -0.18% | 37% | AI-specific, still mildly negative |
| >= +1% | down | 102 | +0.50% | 79% | EM risk-on |
| >= +1% | flat/up | 150 | +0.37% | 65% | AI-led, no headwind to India |

- **Rotation (Taiwan down, India up) is not the 5-year default.** Only the
  last 12 months leaned that way (TAIEX <= -1%, DXY flat/down, n=28: Nifty
  close +0.21%, ~1.4 sigma). Call it a rotation tailwind only when
  `kospi_rotation_read` and KRX/TWSE foreign selling agree.
- **Caveat:** daily bars cannot split Taiwan's pre-open from post-open move,
  and the 0.47 gap correlation is largely the shared US overnight. Rerun the
  test on 5m bars before raising confidence above medium.

## Index-heavyweight results after the close

GIFT and the US tape do not price a stock-specific earnings gap. Before
writing the call, list Nifty top-10 names (Reliance, HDFC Bank, ICICI Bank,
Infosys, TCS, Bharti, ITC, L&T, SBI, Kotak) that reported after the prior
close or the day before: `mac calendar list_events --calendar market-watch
YESTERDAY TODAY`, then the company's own results release. For each, read
the pre-open move (yfinance 5m bars at 09:15, or the nseix/NSE pre-open
strip after 09:08) and add `weight x stock gap` to the GIFT-implied cash
level as its own line in `regime`, not folded into GIFT. A 5% gap in a ~8%
weight is ~0.4% on the index, ~100 points.

Precedent: 2026-11-02. Reliance reported after the 10-30 close and gapped
+5.4%. The call (flat to gap-up, central 23,100) missed the 23,222 open by
~122 points because no results check existed; Reliance alone explains most
of it.

## Is there an index rejig? (answer in every run)

Ask whether any index rebalance takes effect today, or did at the prior close,
and state the answer in `regime` and the summary, "none found" included.
Check two sources; the topic-less headline block does not reliably show it
(missed 2026-12-30).

```bash
curl -s -m 30 -A "Mozilla/5.0" https://www.niftyindices.com/press-release | grep -o 'ind_prs[0-9]*\.pdf[^<]*' | grep -vi 'fixed income\|nifty ipo' | head -8
curl -s -m 25 "https://news.google.com/rss/search?q=Nifty+OR+Sensex+OR+MSCI+OR+FTSE+rejig+OR+rebalancing+when:7d&hl=en-IN&gl=IN&ceid=IN:en" | grep -o '<title>[^<]*' | head -15
```

- **Dates:** an NSE notice "w.e.f. D" is traded at the **close of the session
  before D**. NSE equity indices: last trading day of March, June, September and
  December. MSCI, FTSE and Sensex have their own dates; take them from a dated source.
- **Membership or weights:** open the notice PDF (`pdftotext -layout`) and say
  whether Nifty 50 or Nifty Bank members change, or only weights and other indices.
- **Effect on the call:** the passive flow lands in the closing auction, so it is
  not an opening-gap term. Name the largest estimated in/outflows (broker
  estimates, label them so) and any Nifty heavyweight among them.
- **Next session:** the official close and the bhavcopy basis may be distorted
  (compute the basis against the 15:00-15:30 mean too), and FII/DII cash prints
  for that day are discounted. Put this in `flags.index_rejig`.

## Summary format

Close every run's summary in two labelled parts, in this order:

**Quantitative part:** the numbers read from outside, each dated and sourced
-- implied Nifty gap (points and %), GIFT Nifty, US close, Asia opens, Brent, USD/INR, previous-day FII/DII cash, and the F&O tape (PCR, India VIX). No judgment here; the graph computes nothing, so these are only
the reads.

**Qualitative part (using nodes and edges):** the judgment, built from the
graph -- the up and down drivers by node id, the edge sign and mechanism, the gap arithmetic check, and the verdict with the falsifier. The USD/INR impact block below stays in the summary. End with the verdict and the falsifier.

## USD/INR impact (in every summary report)

Every pass puts a short "USD/INR impact" section in the vault note and in the
chat summary, and fills `current_reads.nodes.usd_inr_spot`:

- Live level against the prior close, and the move since a recent turning
  point. yfinance `INR=X` daily bars have unreliable timing: say so when the
  day's change rests on them.
- What pushes it each way (`us_dollar_index`, `crude_oil_price`,
  `em_capital_flows`), each figure dated.
- Effect on the call: after a 09:08+ auction it is already priced; do not add
  it as a separate gap term.
- Effect on INR gold: a stronger rupee lowers the INR value of gold
  apart from the dollar price.
- The USD/INR level that would turn it into a real headwind or tailwind.

## Policy path vs yield level

A dovish `fed_funds_rate` repricing is not a risk-on offset when
`us_term_premium` is lifting `us_treasury_yields` at the same time
(`meta.how_to_read.risk_on_offsets_caveat`). Check which channel moved the
10y before counting it.

## Never block the main flow waiting for a timed read

If a read is not yet available (the 09:08+ pre-open auction, a 09:15 open
bar, a results release), do **not** sleep or loop inside a Bash call in the
main session. Write the call now as a PASS 1 and schedule the read with one
verb, `mac kitty schedule` (cli-graph task:a5fc841c):

```
mac kitty schedule --at 09:09 --title "india-open auction read 09:09" \
    --cwd <repo> --out <scratchpad>/auction_0909.txt \
    --notify-to <this claude tab id> --close-on-done <scratchpad>/auction_read.sh
```

It opens the tab, waits for the prompt, types one visible wait-then-run line,
then rings this tab with the exit status. A past `--at` or a bad
`--notify-to` is refused before any tab opens; `--dry-run` shows the line.
Find this tab's id with `mac kitty tabs` (the `● claude` row).

The script does `mac browser open --new-window <GIFT url>`, `sleep 10`,
`mac browser read --expect-host nseix.com text`, then
`mac browser close_tab --expect-host nseix.com`. When the notify arrives, read
the `--out` file with `Read`, write PASS 2 from it. Precedent: 2026-11-17, a
15-minute foreground wait for the auction was interrupted by the user.

- The script must open its **own** new nseix window. Reusing an earlier window
  failed (2026-11-17): the user's tab was in front, the guard refused, and the
  file came back empty.
- Delivery is at-least-once: a busy notify also leaves a `comm_send` note, so
  a duplicate message is possible. An empty `--out` file leaves a `comm_send`
  note too; read it with `mac kitty comm_inbox --to you`, clear it with
  `mac kitty comm_ack <id>`.
- The notify line carries the tab title only; keep the skill, date and file
  path in `--title` / `--out` so it is actionable after a /clear.
