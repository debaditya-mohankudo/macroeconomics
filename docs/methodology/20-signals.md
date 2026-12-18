# Stock Tracker — Corroborating Signals

> Part of the stock-tracker methodology. Vocabulary: `~/workspace/stock-tracker-mcp/skills/stock-tracker/stock-tracker-domain.json`.
> Invocation, skip rules and the run-sequence skeleton stay in `skills/stock-tracker/SKILL.md`.
> Step references below (`Step 3b`, `Step 6b`, `Precedent P1`, ...) are indexed by the run sequence in SKILL.md, which maps every step to its methodology doc.

## Step 2b — Delivery % (NSE-listed configs only)

NSE-specific — skip entirely for a config whose `yf_ticker` is BSE-only
(`.BO` suffix) with no NSE listing; there is no equivalent BSE file this
step is written against.

Delivery % answers a different question than volume alone: what fraction
of traded quantity actually settled into demat accounts (real ownership
change) versus intraday/speculative churn that nets out same-day. A
Wyckoff accumulation read (Step 4) infers demand from volume + price
behavior; delivery % is a direct, independent measurement of how much of
that volume was genuine buying-to-hold — it either corroborates the
Wyckoff inference or exposes it as volume without real accumulation behind
it.

**Call `mac stock update_run <slug>` for this step** — it
fetches from NSE's daily "Security Wise Delivery Position" archive
(published after market close, no session/auth headers required —
`https://nsearchives.nseindia.in/archives/equities/mto/MTO_DDMMYYYY.DAT`,
matched against the NSE symbol derived from `cfg["yf_ticker"]` by stripping
the `.NS` suffix) and writes `delivery_data` every run (see `update_delivery()`
in `stock_tracker/utils/update_run.py` for the reference implementation).
`mac stock update_delivery <slug>` re-runs just this step on its
own (e.g. re-fetching later in the day once the archive file has published).
Both fail (each prints `{"error": {"code": "tool_error", "message": ...}}` and exits non-zero) rather than guessing or
backfilling when no row exists yet for today (holiday, file not published,
or symbol mismatch) — same "stop and surface it" discipline as Step 2's bad
yfinance ticker case.

**Safari fallback for today's number.** If the tool call above errors (no
row yet for today — the MTO file sometimes isn't published until well
after close, and yfinance's own cache can lag behind it too), fall back to
reading today's delivery % directly off NSE's live quote page via Safari
rather than giving up on the day's reading entirely:

```bash
mac browser open --new-window "https://www.nseindia.in/get-quotes/equity?symbol=<SYMBOL>"
mac browser read --expect-host nseindia.in text
```

Look for `% of Deliverable / Traded Quantity` in the page text (near
`Traded Volume`, `Traded Value`, `Total Market Cap`) — this is the same
figure as the archive file's last column, just sourced from NSE's own live
page instead of the static `.DAT` file, and it updates as soon as the
session closes rather than waiting for the archive file to publish. Confirm
the `As on <DATE>` timestamp in the page text matches the date being
recorded before writing it to `delivery_data` — do not assume it's today's
close without checking, since the page can still be showing the prior
session if fetched before market open.

**Historical backfill via the same NSE UI.** NSE's "Security-wise Archives"
report (`nseindia.in/report-detail/eq_security`) gives a real historical
delivery-% series (with `DATE`, `DELIVERABLE QTY`, `% DLY QT TO TRADED QTY`
columns and 1D/1W/1M/3M/6M/1Y/5Y/Custom range buttons) — useful for
backfilling `delivery_data` for a config that's new to this tracker, rather
than only accumulating one day at a time. The backing API 404s/503s when
hit directly (even same-origin via `fetch()` from JS) — Akamai bot
protection — so drive the actual page UI instead:

```bash
mac browser navigate --expect-host nseindia.in "https://www.nseindia.in/report-detail/eq_security"
```

Type the symbol into the `#hsa-symbol` autocomplete field via a native
property setter (a plain `.value = ...` assignment doesn't fire React's
change handler) and dispatch an `input` event, then click one of the
date-range buttons (`1D`/`1W`/`1M`/etc. — its `textContent` matches the
button):

```js
const el = document.getElementById('hsa-symbol');
const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
setter.call(el, '<SYMBOL>');
el.dispatchEvent(new Event('input', {bubbles: true}));
// wait ~1s for the autocomplete suggestion to populate/resolve, then:
Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === '1M').click();
```

**Give the table time to render before reading it** — the first `read`
right after clicking can still show the pre-render page; wait a beat (or
re-read once) rather than concluding the fetch failed. Once rendered,
`mac browser read --expect-host nseindia.in text` returns the table as plain tab-separated rows —
parse `SYMBOL`, `DATE`, `DELIVERABLE QTY`, and `% DLY QT TO TRADED QTY`
directly out of that text; no HTML parsing needed. This is the preferred
path for a first-time backfill; the daily MTO archive file remains the
right tool for the ongoing one-row-per-run cadence once history exists.

Unlike Wyckoff/fib (only rewritten when meaningfully changed), **write a
`delivery_data` row every run** — it's a single new daily data point, not a
recomputed state, so there's no "no-op write" to avoid; the row for today
either exists or doesn't yet.

The first ~10 runs for a new config will have `avg_10d_delivery_pct = None`
(not enough history) — that's expected, not an error; don't fabricate a
baseline average before there's real data to average.

**Reading it alongside Wyckoff + fib:**
- Delivery % meaningfully **above** the trailing 10-day average (`delta_vs_avg_pp`
  large positive, e.g. >10pp) *while* price is near a Wyckoff support level or
  a fib retracement level → corroborates accumulation: real demand at that
  price, not just volume.
- Price rallying (e.g. through a Wyckoff resistance level or a fib level)
  on delivery % **below** the trailing average → weak/speculative
  confirmation — volume was there but not real accumulation; treat any
  "breakout" read on that day skeptically.
- Delivery % alone, with no Wyckoff/fib level nearby, is just background
  (context-only).

**Expiry-day caveat — check before reading either bullet above as clean (F&O-eligible
configs only).** Applies only when `cfg["fno"]` is `true`: expiry-day distortion is
derivatives unwind/rollover mechanics in the cash leg, which a stock outside F&O does
not have, so for `"fno": false` configs score delivery/volume normally (thangamayl,
2026-09-29: non-F&O, so a Nifty-expiry Tuesday print was not discounted). `fno` is
confirmed against NSE's F&O lot-size list
(`nsearchives.nseindia.in/content/fo/fo_mktlots.csv`) and set explicitly in every NSE
config; if a config has no `fno` key, check that list and set it before scoring.
For F&O configs, call `stock_tracker.utils.trading_calendar.is_expiry_day()` (checks today
against NSE/BSE's weekly F&O index-expiry days — Tuesday for Nifty,
Thursday for Sensex, per SEBI's 2025 single-weekly-expiry consolidation;
`is_monthly` is also set when it's the last such weekday of the month, the
larger-effect case). If `is_expiry: True`, elevated volume and/or a
depressed delivery % that day are routinely just derivatives
unwind/rollover mechanics, not necessarily a real read on demand either
way — do **not** score an expiry-day delivery print as clean corroboration
*or* as a clean "unconfirmed/speculative" flag using the two bullets above.
Note the caveat in Step 6b's confidence breakdown (discount the
`delivery_vs_confluence` signal toward omitted rather than scoring it as a
drag or a boost) and in the run's watch items, and flag that a clean
delivery read on the day's price action is still owed from a normal
(non-expiry) session. (2026-08-25: Paytm rallied +5.8% to a fresh ATH on a
monthly-expiry Tuesday with delivery % 6.7pp below its 10-day average —
initially scored as an unconfirmed/speculative breakout at 43/100, then
corrected to 50/100 once the expiry-day context was accounted for and the
delivery signal was discounted instead of penalized.)

**Sector-peer relative-strength check — do this before calling a delivery-%
trend stock-specific.** A rising (or falling) delivery-% trend over several
weeks can look like a stock-specific signal when it's actually the whole
sector re-rating together, the same trap the macro-benchmark check in Step
5 guards against for shareholding data. Before reading a multi-session
delivery-% trend (not a single day's reading — that's the Wyckoff/fib
confluence check above) as evidence of something happening at this stock
specifically, pull the same window's delivery % for at least one
`cfg["sector"]["peer_tickers"]` entry via the same NSE archive/Safari method
(Step 2b's primary + fallback sources both work — the peer just needs its
own symbol substituted) and compare the trend, not just the day's number:
- If a peer shows a comparable rise/fall over the same window, read the
  trend as sector-wide — do not claim it as a stock-specific accumulation/
  distribution tell, even if the raw numbers (elevated delivery %, `ALERT`-
  crossing `delta_vs_avg_pp`) look compelling in isolation.
- Only treat a delivery-% trend as stock-specific when it diverges
  meaningfully from the peer's trend over the same window — e.g. this
  stock's delivery % climbing while a peer's stays flat or falls.
- Skip this check entirely if `cfg` has no `sector` block (same skip
  condition as Step 3b) — there's no peer to compare against.
- See Precedent P1 (TCS vs Infosys) in the Precedents section for a worked
  case where every individual delivery-% number looked stock-specific until
  the peer check exposed it as sector-wide.

This mirrors Step 5's macro-benchmark discipline exactly: a signal computed
from a single stock's own data is never enough on its own to call something
stock-specific — it always needs a same-window peer or market-wide
reference before that claim is safe to make.


---


## Step 2b-US — FINRA short-sale volume (US-listed configs only, context-only)

US exchanges publish no delivery figure, so Step 2b is structurally skipped
for NYSE/NASDAQ configs. The closest free daily stand-in is FINRA's Reg SHO
short-sale volume, published ~6 PM ET. Primary source is FINRA's public
Query API (`api.finra.org/data/group/otcMarket/name/regShoDaily`, one row
per reporting facility, summed per date); the `cdn.finra.org` daily file is
a single-date fallback only — it sits behind Cloudflare bot management and
started returning 403 for everything after a per-date backfill burst
(2026-09-15), so never loop it. `update_run(slug)` writes a `short_volume` row for US
configs every run; `mac stock update_short_volume <slug>
--backfill-sessions N` re-fetches on its own or backfills N sessions.

It is **not** short interest and **not** a delivery analogue in meaning:
market-maker liquidity provision is marked short, so a high `short_pct` is
routine and there is no universal norm (ORCL ran 24-42% through Aug 2026), and the file only covers FINRA-reported
(off-exchange) volume — `finra_share_pct` records how much of consolidated
volume that is. Read only the deviation from the stock's own trailing
average (`delta_vs_avg_pp`, NULL until 10 prior rows): a markedly LOW
`short_pct` on a down day means the selling came from long holders
(distribution-consistent); a markedly HIGH one on a down day points to
short-driven pressure that can cover. Check what the trailing window
contains before reading the delta: an earnings week inflates short_pct, so
the first post-print sessions read artificially "low" against it.
Context-only — not a Step 6b signal
and never averaged into the score.

## Step 2c — F&O positioning (F&O-eligible configs only)

Skip entirely unless `cfg["fno"]` is `true` — same skip discipline as the
`sector` block. Only ~180 NSE names are in the F&O segment; for everything
else there is no futures/options data and no signal here.

Where delivery % (Step 2b) measures *settled ownership change*, this
measures *leveraged directional positioning* in the near-month stock
future — a fast, hard-to-fake-but-easy-to-reverse read on what the
derivatives crowd is doing against (or with) the thesis. It is a
**contradiction detector only**: it can flag that positioning is fighting
the standing thesis, and it can never on its own corroborate that the
thesis is right (see Step 6b — `fno_positioning` only ever drags the score,
never lifts it).

**Call `mac stock update_fno <slug>` for this step.** It fetches
NSE's daily UDiFF F&O bhavcopy (a zipped CSV published after close, no
session/auth — `https://nsearchives.nseindia.in/content/fo/BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip`,
matched against the NSE symbol parsed from `cfg["nse_url"]`), takes the
earliest-expiry stock future as "near-month", and writes one `fno_data` row
every run (see `update_fno()` / `fetch_fno_oi()` in
`stock_tracker/utils/update_run.py`). Unlike delivery %, this is **not**
part of `update_run(slug)` — it is a standalone call the skill makes only
at this step. It fails (prints `{"error": {"code": "tool_error", "message": ...}}` and exits non-zero, not a guess or a
backfill) when the file isn't published yet, the config isn't
F&O-eligible, or the symbol has no futures row — same "stop and surface
it" discipline as Step 2b; just note the F&O signal was unavailable that
run.

**The `buildup_label`** is the near-month future's price-move sign
(its own `ClsPric` vs `PrvsClsgPric`) crossed with its OI-change sign:

| price | OI | label | reading |
|---|---|---|---|
| ↑ | ↑ | `long_buildup` | new longs — bullish positioning |
| ↓ | ↑ | `short_buildup` | new shorts — bearish positioning |
| ↑ | ↓ | `short_covering` | shorts closing — up-move may not last |
| ↓ | ↓ | `long_unwinding` | longs closing — down-move may not last |
| — | — | `flat` | move below the noise deadband on either axis |

**Reading it against the thesis:**
- A buildup label **against** the thesis — `short_buildup` while
  `thesis_mode` is `accumulation_watch`, or `long_buildup` while
  `distribution_watch` — **on a meaningful move** (roughly `|price_chg_pct|`
  ≳1% *and* `|fut_oi_chg_pct|` ≳3–5% in a day; smaller than that is routine
  churn, not a signal) is the case worth surfacing: the thesis is being
  actively fought by leveraged money. Raise it as a Step 6 `ALERT`
  contradiction (see `30-confidence.md`) and weigh the Step 6b score down.
- A buildup label **with** the thesis, or `short_covering` /
  `long_unwinding` / `flat`, is context only — note it in the run output,
  but it does not lift the confidence score (positioning is not ownership,
  and it can reverse the next session).
- **PCR(OI)** (`pcr_oi` vs `pcr_prev`, near-month, put OI ÷ call OI): a
  large single-run shift is context for the same "who's positioning which
  way" read — a jump toward more put OI alongside `short_buildup` thickens
  a bearish-positioning case, and vice versa. Do not read an absolute PCR
  level as bullish/bearish on its own; it is the *change* against the
  thesis that matters, and it is never a standalone flag.

**Expiry-week caveat — same as Step 2b's.** Call
`stock_tracker.utils.trading_calendar.is_expiry_day()`. In the run-up to
and on expiry, near-month OI changes are dominated by rollover mechanics
(OI migrating to the next series), not fresh positioning — discount
`fno_positioning` toward omitted for that week rather than reading a
buildup label off it, and note that a clean read is still owed from a
normal week.

**Expiry-DAY gotcha — on expiry day itself, `update_fno`'s near-month is the
contract that is expiring.** `fetch_fno_oi()` picks near-month as
`min(XpryDt)` — the *earliest* expiry present in the file. On every other
session that is the right contract. On expiry day it is the one settling
within hours, which converges mechanically to cash: its price move and its
OI collapse are settlement arithmetic, not a directional bet by anyone.
So the gotcha is not that the number is noisy (that is the rollover caveat
above) — it is that the number is **wrong in kind**. A `long_unwinding` or
`short_covering` label on expiry day is very often just the contract dying.

This is a *known, deliberate* divergence from the other reader of the same
file: `graph_metrics.load_bhavcopy()` takes the nearest expiry **strictly
after** `TradDt`, so it rolls a day earlier and never reports a settling
contract. The two disagree by construction on expiry day — on 2026-09-29
the NIFTY 09-29 contract showed a basis of −28.4 (converging to settlement)
while the 10-27 contract, the one carrying actual positioning, showed
+149.5. Reading the first as a bearish signal would be reading settlement
mechanics as a view.

`load_bhavcopy` was fixed (`ef89274`); `fetch_fno_oi` was deliberately not,
because Step 2c is drag-only and judgment-gated — a human reads the label
against the thesis and can discount it — whereas the graph store calibrates
thresholds against a cross-session series and could not tolerate one
mechanical outlier per month. **So the discounting is your job here.** On
`is_expiry: True`, do not read `buildup_label`, `fut_price_chg_pct` or
`fut_oi_chg_pct` as positioning at all; omit `fno_positioning` from the
Step 6b breakdown and say in the run output that the F&O read is owed from
the next session. If you need the real near-month on an expiry day, read it
from the graph store's `*_near_month_*` metrics rather than from
`update_fno`.

**Single-stock discipline — same as Step 2b's peer check.** A multi-run
drift in PCR or repeated same-direction buildup can be the whole F&O
segment (or the index) repositioning, not this stock. Before calling a
sustained F&O-positioning trend stock-specific, sanity-check it against the
index / a sector peer's near-month buildup over the same window; a single
run's counter-thesis buildup on a large move stands on its own, a
week-long "trend" does not without that check.


---

## Step 3 — Fetch news (last 24–48h)

**Before searching, load this stock's already-seen URL log** so time isn't
spent re-fetching/re-classifying the same articles every run —
`news_tools.py`'s dedup only catches a repeat URL *after* it's already been
fetched; `news_seen.py` (`stock_tracker/utils/news_seen.py`) catches it
before that fetch happens at all. There's no candidate URL list to filter
*before* searching (web search doesn't take a URL denylist), so instead
pull the current seen-log's URLs and hold them in context to skip
re-visiting/re-reporting:

```bash
cd ~/workspace/stock-tracker-mcp
uv run python -c "
from stock_tracker.utils.news_seen import load_seen
print('\n'.join(load_seen('{{cfg.slug}}').keys()))
"
```

**Retention: `news_events` keeps 60 days.** After the insert, prune older rows
(the seen-URL log is backfilled first, so pruned URLs are not re-fetched):

```bash
uv run python -m stock_tracker.utils.news_tools prune <db_path> {{cfg.slug}}
```

**Pass -1 — Broad-market-sentiment cascade (ALWAYS run, before Pass 0 or
any news search).** A stock's own price move is only interpretable once
you know how much of it is market structure vs. idiosyncratic. Read the
day's move in this order, cheapest/broadest signal first:

1. **Broad market** — Nifty 50 (or Sensex) %change for the trading date.
   Already sitting in the text dump from the live-quote page pull (Step 2)
   — no extra fetch needed.
2. **Cap-tier** — the config's `sector.cap_tier_benchmark_ticker`, if set
   (skip if `null`, per Step 3b).
3. **Sector** — the config's `sector.benchmark_ticker` and `peer_tickers`,
   via `sector_relative_strength` (Step 3b).
4. **Stock** — the tracked stock's own move, now read *relative to* the
   three levels above, not in isolation.

A stock down on a day the index/sector is down more is relative strength,
not weakness — and a stock down on a flat/up index/sector is the
idiosyncratic case actually worth digging into with news search. Doing
this before Pass 0 avoids reading a broad selloff as company-specific (or
missing a genuinely stock-specific move because the index also dipped a
little that day). Caught live 2026-09-24 on `hdfcbank`: the stock closed
-1.13% on a day Nifty was -1.64% and Bank Nifty -1.85% — outperformance at
both the market and sector level, not the stock-specific weakness a naive
read of "-1.13%, red day" would suggest.

**Pass 0 — NSE corporate announcements (NSE configs; first-party, ALWAYS
run, before any web search).** NSE's own filing feed is the ground truth
for "did anything official happen"; web results can be stale, re-dated by
aggregators, or surface an old story as fresh (2026-08-28: a Happiest
Minds/ITC Infotech headline that was actually from July). Open
`cfg["nse_url"]`, click the `div.menu-item` tab labelled `Announcements`
(scope the selector to `div.menu-item` — several page elements share that
text), set the date range to cover back past `prior_news_date` (the `1W` /
`1M` buttons), and read the paginated list — each row has a
`Broadcast: <DATE> <TIME>` stamp and a one-line summary, newest first. Walk
top-down, stop at `prior_news_date`. For any row that could move the thesis
(a `News Verification` / exchange clarification, a `Scheme of Arrangement`,
a board-meeting notice, an acquisition/open-offer/delisting filing),
`curl` its PDF and read it — the one-line summary is not enough. Full
navigation + PDF steps: `docs/nse_navigation.md` §2–3. **Always read the
Board Meetings tab too, every run** (same `div.menu-item` click, newest
row first): it carries the results / bonus / dividend board-meeting
intimation and its Broadcast date, often a week or more before any news
item. Do not write "results date unconfirmed" into `next_watch` until this
tab and the company's own IR site (e.g. `ir.paytm.com`) have both been
read. Missed 2026-10-19 (paytm): the run and a web search both reported no
Q2 FY27 date, while NSE had shown the 26-Oct board meeting since 10-14.
Put any dated board meeting on the market-watch calendar (Step 7). Skip
Pass 0 only for a BSE-only config (no `nse_url`); for those, the BSE
announcements page is the equivalent first-party source.

**Then DuckDuckGo via Safari, in two passes — both inline (not via a
subagent; a subagent adds round-trip latency not worth it for a handful of
searches Claude runs and classifies itself in the same turn). Do not
delegate classification out either.** The `WebSearch` tool is not used here
— it has repeatedly returned stale, irrelevant results for Indian equities
(2026-08-28: it returned 2020 IPO-era pages for `happiest_minds` on a day
the stock fell 6% on a concrete, widely-reported ITC Infotech
stake-sale/delisting story, and the run relying on it logged "no fresh
catalyst found"). Keep it only as a last-ditch fallback if *both*
DuckDuckGo passes below fail in the same run.

Both passes drive DuckDuckGo through Safari rather than the scriptable
`ddg_news.py` HTTP endpoint: that endpoint is unofficial and serves an
"anomaly" / rate-limit interstitial under even light repeated use
(2026-08-31: it blocked on 2 of 6 `happiest_minds` queries in a single
run while the Safari news vertical returned every one cleanly). A real
browser session is not rate-limited the same way. `ddg_news.py` stays only
as the scriptable fallback for Pass 1 when Safari itself is unavailable.

**Pass 1 — DuckDuckGo web results via Safari (the relevance sweep, always
run).** The plain web tab (no `iar=news`) is relevance-ranked with no
reliable per-item date — this is what catches blogs / brokerage notes /
press releases / aggregators that never reach the news vertical. Run every
`cfg["news_queries"]` entry plus a `"<display_name> stock news"` query (use
`"<display_name> stock news"`, not a bare `"<display_name>"` — the bare
name pulls in the company's own site, retail listings, and social
profiles; appending `stock news` keeps the sweep on market/equity
coverage):

```bash
mac browser open --new-window "https://duckduckgo.com/?q=<url-encoded query>"   # first query
mac browser navigate --expect-host duckduckgo.com "https://duckduckgo.com/?q=<url-encoded query>"     # later queries, same tab
mac browser read --expect-host duckduckgo.com text     # titles + snippets
mac browser read --expect-host duckduckgo.com links    # real result URLs
```

Close your DDG tab at the end with `mac browser close_tab --expect-host duckduckgo.com`.
One query per `navigate`/`read` cycle — DDG shows one result set per page.
The page is JS-rendered, so if the first `read` looks empty, wait a beat
and re-read once before moving on. `https://html.duckduckgo.com/html/?q=<query>`
is a lighter no-JS alternative if the JS page is flaky. Scriptable
fallback only if Safari is down: `uv run python -m
stock_tracker.utils.ddg_news "<query 1>" "<query 2>" ...` (raises
`DDGBlocked` on the anomaly page — wait and let Pass 2 carry the run).

**Pass 2 — DuckDuckGo News vertical via Safari (the recency pass, the
authority on what's new).** The web tab has no date order; the News
vertical does — it carries a per-item "N hours/days ago" stamp. For the
two or three broadest `cfg["news_queries"]` (the ticker name, the promoter
name, any live deal/event keyword) plus `"<display_name> stock news"`
(same reasoning as Pass 1 — not a bare `"<display_name>"`):

```bash
mac browser navigate --expect-host duckduckgo.com "https://duckduckgo.com/?q=<url-encoded query>&iar=news&df=w"
mac browser read --expect-host duckduckgo.com text     # headline + source + "N hours/days ago", newest first
mac browser read --expect-host duckduckgo.com links    # real article URLs for those headlines
```

`df=w` scopes to the past week (`df=d` past day, `df=m` past month — widen
to `m` if `prior_news_date` is more than a week back). Results come
newest-first. Walk them **top-down (newest → oldest)** and stop once you
reach items at or before `prior_news_date` (or older than 48h if no prior
date) — everything above that line is what this run reports; below it is
already-seen history. The most recent item sets the new `prior_news_date`.
The page is JS-rendered — if the first `read` looks empty, wait a beat and
re-read once before concluding nothing came back.

**Pass 3 — demand-driver sweep (process step `step_3a`; runs for any config
with a `sector` block -- search capex when the thesis rides on it, otherwise
the sector's relevant demand driver).** Company-name queries only find news that names the
company; a policy or capex approval that moves the whole sector never does.
When the config's `knowledge_graph` carries a capex/demand plug (e.g.
`government_capex`, `private_capex_cycle`, `datacenter_power_demand`), or the
stock is a capital-goods/infra/utility name, also search the *driver*, not
the ticker -- government capex (Cabinet approvals, scheme outlays, Centre
capex vs budget from CGA data, utility/PSU capex plans, tender awards) and
private capex (order announcements, capacity-expansion plans, hyperscaler or
industrial pledges) **for that sector**. Put 2-3 such queries in
`cfg["news_queries"]` (e.g. "India government capex power transmission grid
scheme Cabinet approval") so they run every pass. Read the owner graph's
`watch_next` for the plug first (`merge_graphs.py --plug-status`); it dates
the last print. Classify a hit as `sector_demand` context, not as
company news: it calibrates Step 3d/6b but is not itself a scored signal.
Origin: 2026-10-01 enrin run found no catalyst for a +4.2% day via name
queries; the Rs 1.86 lakh cr PM DHARA / GEC-III Cabinet approval (30 Sep) only
surfaced when the user asked about government energy capex.

**Merge Pass 0 + both DDG passes**, skip any result whose URL is already in
the seen log, and classify each surviving result inline (see below). An NSE
filing from Pass 0 always outranks a web report of the same event — cite
the filing, and treat a web story it contradicts as stale.

**Catalyst gate — do not conclude "no catalyst" on a >3% move.** If
`abs(pct_change)` from Step 2 is ≥3% (or Step 6 raised a volume-spike /
price ALERT) and the merged search still turned up nothing new, that is a
signal the search missed something, not that the move was newsless. Before
writing "no fresh catalyst found" into the checkpoint: re-run Pass 2 with
`df=d` plus deal/M&A/stake/block-deal keywords, re-run Pass 1 (Safari web
tab) with the same targeted keywords, and re-check Pass 0 (NSE
announcements + Board Meetings tab, widening the date range). Only after all
three come up empty -- *and* Pass 3's sector-driver sweep has been run for
capex-driven names -- may the run record the
move as newsless — and it should say "no catalyst found despite a targeted
search," not imply none exists.

For each result found:
1. Skip if the URL is already in the seen log, or published before `prior_news_date` (or older than 48h if no prior date).
2. Label each item and hand the batch to
   `mac stock classify_announcements <slug> --items '<JSON list>'`. Call it
   with no `--items` to read back the closed decision schema
   (`category`, `sentiment`, `thesis_effect`, `materiality`, `confidence` 0–1) —
   the tool owns the enums, so they are not restated here. Each item is
   `{date, headline, source, url, category, sentiment, thesis_effect,
   materiality, confidence}`; `thesis_effect` is judged against
   `cfg["invalidation_trigger"]` (`unclear` when that is null/vague).

The tool skips URLs already in the seen log, validates each item
individually, inserts items at/above `threshold` (default 0.8, per-call)
through `news_tools.py`'s dedup (URL, exact headline, >50% same-day keyword
overlap — never `INSERT OR IGNORE`), marks only those URLs seen, and logs
every decision to `classifier_decisions` in `mcp_tool_log.db` (calibration
trail; `human_override` / `price_ret_*` filled later). Judge only what comes
back under `needs_review` (invalid or low-confidence — neither inserted nor
marked seen), fix or confirm the labels, and resubmit. Report `inserted` /
`duplicates` from the response, since some of the batch may have been deduped.
Classification stays inline — the tool validates and records, it does not
label.

`news_tools.py` remains as the CLI fallback for a bare insert without the
decision log.
batch may have been silently deduped.


---

## Step 3b — Sector & relative-strength context (skip if `cfg` has no `sector` block)

A single stock's Wyckoff read can't tell you whether a move is *stock-specific*,
*sector-wide*, or just *the cap-tier it trades in moving as a group* — a
cyclical small-cap grinding down 20% means something different if its sector
peers are down 25% and small-caps broadly are down 20% (both, mostly
market-structure, weight the technical signal less) versus flat on both
(idiosyncratic, weight it more). This step is deliberately **multidimensional**
— sector index AND cap-tier index where both apply — not a single benchmark.
It exists to add that context, not to replace the Wyckoff read.

Configs with a `sector` block look like:

```json
"sector": {
    "name": "IT Services",
    "cyclicality": "cyclical",
    "peer_tickers": ["INFY.NS", "HCLTECH.NS", "WIPRO.NS", "TECHM.NS"],
    "benchmark_ticker": "^CNXIT",
    "cap_tier": "large",
    "cap_tier_benchmark_ticker": null
}
```

`cyclicality` is `"cyclical"` or `"defensive"` — informative context for how
much weight to put on a drawdown (a cyclical sector's decline is more often
sector rotation than company-specific distress; a defensive sector's
decline is more often idiosyncratic).

`benchmark_ticker` should be an actual **sector index** where one exists on
yfinance, not a single bellwether stock — a single company (even a large,
liquid one) carries its own idiosyncratic drivers that have nothing to do
with the tracked stock's sector, so it answers a fuzzier question than a
real index does.

`cap_tier` (`"large"` / `"mid"` / `"small"`) and `cap_tier_benchmark_ticker`
add the second dimension — is the *market-cap bucket* this stock trades in
moving together, independent of sector? Classify by actual market cap
(`yf.Ticker(t).info["marketCap"]`), not by reputation — roughly large ≈ top
100 by market cap, mid ≈ 101–250, small ≈ everything below (cutoffs move
over time, so check current AMFI/SEBI classification if precision matters).
Set `cap_tier_benchmark_ticker` to `null` for a large-cap stock — its sector
index is already large-cap-weighted, so a separate cap-tier check is
redundant.

Verify data availability before picking any index ticker — plausible-looking
names frequently 404 or return almost no history on yfinance, and the
correct working ticker format is not always the obvious one:

```bash
uv run python3 -c "
import yfinance as yf
tk = yf.Ticker('<candidate ticker>')
df = yf.download('<candidate ticker>', period='1y', interval='1wk', progress=False, auto_adjust=True)
print(df.shape, '|', tk.info.get('longName'))  # want ~50 weekly bars; a handful means don't use it
# ALSO confirm longName actually matches what you think the ticker is --
# a ticker can return data under a name you didn't expect (e.g. ^NSMIDCP
# returns 'NIFTY NEXT 50', not a midcap index, despite the ticker name).
"
```

Known-good NSE index tickers (verified 2026-08-03, all ~52 weekly bars/1y):
- Sector: `^CNXIT` (Nifty IT), `^CNXCONSUM` (Nifty Consumption — closest
  available proxy when no dedicated sector index exists, e.g.
  jewellery/gems), `^CNXAUTO` (Nifty Auto), `^CNXFMCG` (Nifty FMCG)
- Cap-tier: `NIFTYMIDCAP150.NS` (Nifty Midcap 150), `NIFTYSMLCAP250.NS`
  (Nifty Smallcap 250)
- Broad-market fallback: `^NSEI` (Nifty50)

Confirmed **unusable** despite plausible names — don't retry these without
re-verifying: `NIFTY_CONSR_DURBL.NS`, `NIFTY_MIDCAP_100.NS`-style
underscore variants generally 404, `^CNXSC`/`NIFTYSMALLCAP100.NS`/most other
small-cap-index guesses. `^NSMIDCP` resolves but is actually "NIFTY NEXT
50," not a midcap index — a naming trap, confirmed via `tk.info["longName"]`.

**Call `mac stock sector_relative_strength <slug>` for this
calc** — one `yf.download()` batch call over the tracked ticker, its
`peer_tickers`, `benchmark_ticker`, and `cap_tier_benchmark_ticker` (if
set), returning `pct_6mo`/`pct_3mo` per ticker (see
`sector_relative_strength()` in `stock_tracker/utils/update_run.py` for the
reference implementation). Returns `{"skipped": True}` for a config with no
`sector` block, or raises with the offending ticker named if one candidate
in the batch has no overlapping price history (e.g. a stale/delisted
symbol — happened with `LTIM.NS` in `coforge.json`'s peer list, 2026-08-09;
fix the config's ticker list, this isn't something to retry around). Only
fall back to the manual script below if the tool errors or is unavailable.

```bash
cd ~/workspace/claude_for_mac_local && uv run python - <<'EOF'
import yfinance as yf

tickers = ["{{cfg.yf_ticker}}"] + {{cfg.sector.peer_tickers}} + ["{{cfg.sector.benchmark_ticker}}"]
if {{cfg.sector.cap_tier_benchmark_ticker}}:
    tickers.append({{cfg.sector.cap_tier_benchmark_ticker}})
df = yf.download(tickers, period="6mo", interval="1wk", progress=False, auto_adjust=True)["Close"].dropna()

pct_6mo = ((df.iloc[-1] / df.iloc[0]) - 1) * 100
pct_3mo = ((df.iloc[-1] / df.iloc[-13]) - 1) * 100 if len(df) > 13 else None

print("6-month % change:")
print(pct_6mo.round(1).to_string())
if pct_3mo is not None:
    print("\n3-month % change:")
    print(pct_3mo.round(1).to_string())
EOF
```

Read the result multidimensionally: is `cfg["yf_ticker"]`'s move in line
with its sector peers/index? In line with its cap-tier index? Both,
neither, or one but not the other each tell a different story — e.g. "down
with the sector but *not* down with small-caps broadly" points more at a
sector-specific issue than a market-structure one, and vice versa.
Summarize in one line for the run's output and for the thesis checkpoint
notes (Step 7) — e.g. *"Peers down 15-22% over 6mo, this stock down 45% —
meaningfully underperforming its own sector, not just cyclical rotation"* or
*"Sector-wide decline (peers -18% to -30%), this stock's -25% is in line —
read the Wyckoff signal as sector-driven, not company-specific."*

(context-only)


---

## Step 3c — Sector forecast for next quarter (skip if `cfg` has no `sector` block)

Quarterly cadence, same skip condition as Step 3b (no `sector` block, no
signal — there's no sector to forecast). Unlike Step 3b (which reads *where
the sector has been* over the last 3–6 months), this reads *what analysts/
brokerages expect the sector to do next quarter* — forward-looking
commentary, not trailing price action. It's the sector-level counterpart to
Step 5b-ii's stock-level analyst consensus: same idea, one level up.

Check `prior_sector_forecast.quarter`. If it matches the current quarter,
**skip** — no need to re-search for commentary already logged this quarter.

Web-search for sector/brokerage outlook commentary using `cfg["sector"]["name"]`,
e.g. `"<sector name> sector outlook Q<next-quarter> brokerage"` /
`"<sector name> stocks next quarter outlook analyst"`. Look specifically for
forward-looking statements (brokerage notes, sector outlook pieces) — not
routine news headlines already covered by Step 3, and not backward-looking
recaps of the quarter just ended.

From what's found, classify a single `outlook` for the sector next quarter:
- `bullish` — multiple sources expect the sector to outperform / see tailwinds
- `bearish` — multiple sources expect the sector to underperform / see headwinds
- `neutral` — sources expect flat/range-bound, or no strong view either way
- `mixed` — sources genuinely disagree (some bullish, some bearish) — do not
  force this into bullish or neutral just to pick one; `mixed` is itself the
  honest read when brokerages are split

Write a one-line `summary` capturing the actual reasoning (e.g. "Brokerages
flag margin tailwinds from rupee depreciation and a pickup in US/EU
discretionary IT spend for Q3FY27; 3 of 4 sources bullish, one flags demand
uncertainty") — not just the label. `sources` is a comma-separated list of
publication names (not URLs — same spirit as `analyst_forecasts.source`).

**Do not fabricate an outlook if the search turns up nothing usable** — if
there's no real forward-looking sector commentary to find, leave the quarter
unlogged and say so plainly in output, same discipline as every other "don't
invent it" rule in this skill. A single quarter with no sector_forecasts row
is a valid, honest result.

```python
import sqlite3, os
db = sqlite3.connect(os.path.expanduser("{{cfg.db_path}}"))
db.execute("""
    INSERT OR REPLACE INTO sector_forecasts (quarter, outlook, summary, sources)
    VALUES (?, ?, ?, ?)
""", (quarter, outlook, summary, sources))
db.commit(); db.close()
```

**Reading it alongside the stock's own thesis.** (context-only) A
`bearish` sector outlook doesn't make this stock's `accumulation_watch`
thesis wrong on its own, but it's a headwind worth naming in the thesis
checkpoint's `watch_items` (Step 7); a `bullish` sector outlook lining up
with an already-bullish stock-level read is corroboration worth naming, not
a new standalone trigger.


---

## Step 3d — Knowledge-graph `watch_next` check (skip if `cfg` has no `knowledge_graph`)

Optional per-stock scaffolding, context-only. Skip entirely when
`cfg["knowledge_graph"]` is unset or the file it names does not exist.

When it is set, the value is a repo-relative path (e.g.
`stock_knowledge_graphs/<slug>-growth-prospects-domain.json`) to the
**fundamentals / growth-prospects companion graph** for this stock. It is
the counterpart to this skill's price-action tracker, and the two are read
together, never conflated: the graph is valuation / earnings-power /
sentiment *vocabulary* (what the terms mean and what they bear on); the
config + DB are the *technical* read (Wyckoff, fib, DMA, delivery,
shareholding). Nothing in the mechanical pass consumes the graph — reading
it is this step's judgment call.

What to use, and when:

- **`watch_next`** — the living section, a dated snapshot overwritten each
  time the graph is updated (its `_note` says as much). Read `regime`,
  `growth_tailwind_now`, `overhang_overheat_now`, `relative_strength` and
  `flags`. Use it to:
  - **sanity-check the Step 3 news pass** — a catalyst the graph already
    frames (a completed acquisition, a known JV, a guidance cut already
    absorbed) is *not* "new news"; only something the graph doesn't already
    carry is.
  - **calibrate Step 6b** — a rich `valuation_multiple` / mostly-Hold
    sell-side listed under `overhang_overheat_now` is a standing
    price-extension headwind; a listed `overhang` that just materialised in
    this run's news is corroboration, not a fresh independent signal.
- **`nodes` / `edges`** — only if a specific signal needs grounding ("what
  is this term here, what does it feed"). Not something to walk every run.

Do **not** re-derive the whole fundamental thesis each run — the graph is
reference, the daily job is the diff. A quiet day where nothing in
`watch_next` moved is a valid result, same as a quiet day anywhere else in
this skill.

**Refreshing the graph.** If this run's findings materially diverge from
what `watch_next` records — its `relative_strength` numbers are stale
against Step 3b's fresh pull, a `watch_next.flags` gap got filled, a listed
`overhang`/`tailwind` just triggered or lapsed — refresh the `watch_next`
section: update the numbers *and* the prose `read`/`regime` that lean on
them, and bump `meta.as_of` + `watch_next.updated`. Leave `nodes`/`edges`
alone unless a genuinely new term is needed (that is a bigger change and a
design decision, per the graph-maintenance conventions in the repo
`CLAUDE.md`). The graph is tracked in git and a `watch_next` refresh is
**its own commit**, separate from the tracker run's config/DB writes (see
Hard rules). Edit the file surgically — do not `json.load` +
`json.dump(indent=2)`, which reformats the compact one-object-per-line
`nodes`/`edges`. Re-run `uv run python scripts/merge_graphs.py --validate <file>`
afterward and confirm it reports no problems.


---

## Step 4a — Fibonacci retracement levels

**Covered by the same `mac stock update_run <slug>` call as Step
2/4/4c** — runs `update_fib()` (see `stock_tracker/utils/update_run.py`) and
writes `fib_levels` only when the swing high/low changed (a new extreme
printed) or `nearest_level`/`distance_pct` moved meaningfully (±0.5pp) from
`prior_fib`. There is no manual fallback for this step — same as Step 4, the
standalone `wyckoff_anlayzer` project is no longer maintained; if the tool
errors, stop and investigate.

Ticker-agnostic, runs for every config regardless of `thesis_mode`. Identifies
the most recent significant swing (high→low for an uptrend read, or
low→high for a downtrend read) over `cfg["wyckoff_period"]` and derives the
standard retracement levels, then checks whether the current close sits near
one of them — a fib level lining up with a Wyckoff support/resistance read
(Step 4) is a stronger confluence signal than either alone; a level with no
such overlap is weaker context, not a standalone trigger.

A "confluence" note is worth one line in `notes` when a fib level sits
within ~1% of the Wyckoff `support_level`/`resistance_level` from Step 4 —
e.g. `"61.8% retracement (₹412) confluent with Wyckoff support (₹408)"`. Do
not invent confluence when the levels are actually far apart.


---

## Step 4c — DMA (moving average) signal

**Covered by the same `mac stock update_run <slug>` call as Step
2/4/4a** — runs `update_dma()` (see `stock_tracker/utils/update_run.py`) and
writes `dma_levels` only when `crossover_state` is not `"none"` (a real
golden/death cross just happened — always worth logging) or `gap_20_50_pct`
moved ≥1pp from `prior_dma`, and skips writing (returning an error in its
`dma` sub-result) if there's not even enough history for a 20DMA. There is
no manual fallback for this step — same as Step 4/4a, the standalone
`wyckoff_anlayzer` project is no longer maintained; if the tool errors, stop
and investigate.

Ticker-agnostic, runs for every config regardless of `thesis_mode` — same
category of context as Step 4a's fib levels: a second, independent
technical read to corroborate or contradict the Wyckoff phase, not a
standalone buy/sell trigger on its own.

**Enough history matters.** A 200DMA is meaningless (and
`pandas.rolling(200)` silently returns `NaN`, which is easy to mistake for
"no signal" instead of "not enough data") on a config whose `wyckoff_period`
is shorter than 200 trading days, or on a recently listed stock. Windows
that can't be filled from history (e.g. 200DMA on 100 days of data) come
back `None`, not fabricated or zero-filled; the tool itself skips the whole
write if there isn't even enough for a 20/50DMA.

**Crossover detection.** A sign flip in `gap_20_50_pct` vs. `prior_dma`
(prior ≤0, now >0) is a `golden_cross` (20DMA crossed above 50DMA —
bullish); the reverse (prior ≥0, now <0) is a `death_cross` (bearish). No
sign flip → `crossover_state` is `"none"` — the gap widening or narrowing
without actually crossing is still worth noting (e.g. "20/50 gap narrowed
from 8.2% to 3.5% over the past week — approaching a death cross") but is
not itself a crossover event.

**Reading it alongside Wyckoff/fib.** The short/medium-term averages
(10/20/50DMA) and the long-term ones (100/200DMA) can disagree — e.g.
price below the 10/20/50DMA band but still above the 200DMA just means a
long, large prior markup hasn't fully unwound yet in the slow averages;
it's not a contradiction, it's the slow averages lagging. Read
`price_vs_200` as the long-term trend context and the 20/50 relationship
as the thing that actually moves on a session-to-session basis. A
`golden_cross`/`death_cross` that lines up with a Wyckoff Spring/SOS or a
fib confluence (Step 4a) is a stronger combined signal than any one of the
three alone; one with no such overlap is still worth flagging (see Step 6)
but weaker context on its own.


---

## Step 4d — VPOC (Volume Point of Control) read

Ticker-agnostic, runs for every config regardless of `thesis_mode`
(context-only). VPOC is a volume-profile read on the same already-fetched OHLCV window as
Wyckoff/fib/DMA (no separate download): 50 equal-width buckets across the
typical-price range (`(High+Low+Close)/3`), each day's volume accumulated
into the bucket containing that day's typical price. The bucket with the
most volume is the VPOC — a support/resistance/magnet price level, not a
pattern-matching label, so it doesn't need the "hedge it as a read" caveat
the old wave-count heuristic did.

**Covered by `mac stock update_run <slug>`** — same single call
as Steps 2/4/4a/4c. It returns `vpoc_price`, `lookback_days`, `bins` (50),
`poc_volume_share` (winning bucket's share of total volume — also the
confidence proxy), `price_vs_vpoc` (`above`/`below`/`at`, 0.5% "at"
threshold), `distance_pct`, `confidence` (`30 + poc_volume_share*200`,
capped at 70), and `notes`. It writes `vpoc_state` only when `vpoc_price`
has moved more than 1% from `prior_vpoc` (`VPOC_CHANGE_THRESHOLD_PCT =
0.01`). VPOC does **not** run any sector/cap-tier divergence check — unlike
the old Elliott Wave heuristic, it is computed independently of any
benchmark/peer series. Only fall back to a manual script if the tool
errors or is unavailable — see `compute_vpoc()`/`write_vpoc()` in
`stock_tracker/utils/update_run.py` for the reference implementation to
reproduce by hand if needed.

**Reading the result alongside Wyckoff/fib/DMA (context-only).** A
`vpoc_price` lining up within ~2% of a Wyckoff resistance level or
a fib level is worth a one-line note ("VPOC ₹X sits near the 0.618 fib ₹Y —
multiple methods converging on a similar zone"). Weight the read by `poc_volume_share`: a low share means the
volume was spread thin across the range and the level is a weak magnet —
say so rather than presenting a low-conviction VPOC as decisive.


---

## Step 5 — Shareholding (quarterly cadence only)

**Skip for US-listed configs (NYSE/NASDAQ).** There is no BSE/NSE shareholding-
pattern filing for a US listing, so this step does not apply -- the same way
Step 2b is structurally skipped (see Step 2b-US). Gate on the exchange, not on
`bse_scrip_code` being null: an NSE config with a null code still needs the
BSE lookup below. The process graph encodes this as
`gate_has_disclosed_shareholding`.

Check `prior_shareholding.quarter`. If it's the current quarter, **skip** —
no new filing available yet.

Only fetch if a new quarter has started since the last logged entry:
- Source: BSE shareholding pattern filing, scrip code `cfg["bse_scrip_code"]`
  (if `null`, look it up via BSE company search first — do not guess one)
- Extract: promoter %, FII %, DII %, retail %

```python
db.execute("""
    INSERT OR IGNORE INTO shareholding (quarter, promoter_pct, fii_pct, dii_pct, retail_pct)
    VALUES (?, ?, ?, ?, ?)
""", (quarter, promoter_pct, fii_pct, dii_pct, retail_pct))
```

### Step 5's trend read — institutional confirmation/disconfirmation

Whenever this step actually fetches a new quarter (i.e. did not skip above),
read the new filing as a signal, not just a logged fact — this is the
shareholding-trend counterpart to Step 4a (fib) and Step 2b (delivery %):
disclosed ownership change is a third, independent data domain from price
action, so it either corroborates or contradicts what Wyckoff/fib/delivery
are currently reading.

```python
fii_delta      = round(fii_pct      - prior_shareholding.get("fii_pct", fii_pct),      2) if prior_shareholding else None
dii_delta      = round(dii_pct      - prior_shareholding.get("dii_pct", dii_pct),      2) if prior_shareholding else None
inst_delta     = round((fii_delta or 0) + (dii_delta or 0), 2) if prior_shareholding else None
promoter_delta = round(promoter_pct - prior_shareholding.get("promoter_pct", promoter_pct), 2) if prior_shareholding else None
```

`inst_delta` (combined FII+DII, quarter-over-quarter, in percentage points)
is the number to read against the *current* Wyckoff phase / fib position —
not the phase at the time the prior quarter's filing was recorded, since
the technical read may have moved on since then:

- **`inst_delta` > +1pp** while the current Wyckoff phase is an accumulation
  read (Phase B/C, Spring, or price sitting near a Wyckoff/fib support
  confluence) → institutions are actually adding into the same zone the
  technical structure calls accumulation — real corroboration, a stronger
  claim than delivery % or fib can make alone since it's disclosed
  ownership, not inferred flow.
- **`inst_delta` < −1pp** while the current Wyckoff phase still reads
  accumulation, or price is holding above a Wyckoff/fib support → a
  contrary signal worth surfacing even when `promoter_pct` itself didn't
  move (the existing "promoter % changed" ALERT rule doesn't catch this —
  FII/DII can walk out quietly while promoter holding sits still).
- Do not claim corroboration or contradiction unless the *current* Wyckoff
  phase / price-vs-level state is checked at the time of this read, not
  assumed from the last time Step 4/4a ran.

**Macro-benchmark check — do this before applying the flag rules below.**
A stock-level FII/DII delta can look like a stock-specific signal when it's
actually market-wide rotation. Before reading `inst_delta` as
corroboration/contradiction, check the vault's `Monthly/FII_DII_YYYY-MM.md`
notes (already maintained by `market-intel-fii-dii-check`) for the same
window and compare direction and rough scale:
- If the market-wide monthly FII net is sharply negative (broad exodus) and
  DII net is sharply positive (broad absorption) over the same quarter,
  and the stock's own FII-down/DII-up move is *directionally consistent* with
  that market-wide flow, read it as macro-driven — do not flag `WATCH` for
  "quiet institutional exit" even if `inst_delta` crosses the −1pp threshold,
  since every stock in the market is seeing similar rotation, not this one
  specifically.
- Only treat `inst_delta` as a stock-specific signal (positive or negative)
  when it moves *against* or *further than* what the market-wide flow for
  that window would explain — e.g. FII continuing to sell a stock while
  market-wide FII flow has already turned net positive again is a real
  divergence worth flagging; matching a broad exodus everyone is seeing is not.
- See Precedent P2 (HDFC Bank) in the Precedents section for a worked case
  where a stock's FII/DII delta matched a market-wide rotation and was
  correctly read as macro-driven rather than stock-specific.

This context is inherently a quarter stale relative to the day's Wyckoff/fib/
delivery reads — label it as such in the interactive output and the `live` block,
don't present it as same-day-fresh.


---

## Step 5b — Quarterly results and analyst forecasts

### 5b-i: Quarterly results

Check `prior_quarterly.quarter`. If it matches the latest published quarter, **skip**.

Source order: (1) BSE result filing, scrip code `cfg["bse_scrip_code"]`;
(2) Moneycontrol / Tickertape quarterly financials.

**Write `quarter` via `stock_tracker.utils.quarter_format.normalize()`** —
canonical form is `FY<yy>-Q<n>` (e.g. `"FY27-Q1"`), never `Q<n>FY<yy>`; see
that module's docstring for why the digit order matters for sorting.

```python
import sqlite3, os
db = sqlite3.connect(os.path.expanduser("{{cfg.db_path}}"))
db.execute("""
    INSERT OR REPLACE INTO quarterly_results
    (quarter, report_date, revenue_cr, revenue_est_cr, pat_cr, pat_est_cr,
     ebitda_margin_pct, eps, yoy_revenue_pct, yoy_pat_pct, beat_miss, notes)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""", (quarter, report_date, revenue_cr, revenue_est_cr, pat_cr, pat_est_cr,
      ebitda_margin_pct, eps, yoy_revenue_pct, yoy_pat_pct, beat_miss, notes))
db.commit(); db.close()
```

**beat_miss:** `"beat"` if PAT > estimate by >3%, `"miss"` if < by >3%, else `"inline"`.

### 5b-ii: Analyst consensus (weekly cadence)

Only update if `prior_forecast.date` is more than 7 days old. Source:
Tickertape / Moneycontrol broker recommendations for `cfg["yf_ticker"]`.

```python
db = sqlite3.connect(os.path.expanduser("{{cfg.db_path}}"))
db.execute("""
    INSERT OR REPLACE INTO analyst_forecasts
    (date, target_price, analyst_count, buy_count, hold_count, sell_count,
     next_earnings_date, fy_rev_est_cr, fy_pat_est_cr, source)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""", (today, target_price, analyst_count, buy_count, hold_count, sell_count,
      next_earnings_date, fy_rev_est_cr, fy_pat_est_cr, source))
db.commit(); db.close()
```

