# NSE Website Navigation Reference

Reusable Safari/JS patterns for pulling data directly from NSE's website
(nseindia.in), discovered and verified while running the `/stock-tracker`
skill. NSE's site is a client-side rendered SPA — most of what looks like
separate "pages" are actually panel swaps within the same URL, so plain
`navigate()` calls often aren't enough; you need to click the right
in-page element via JS.

Every config already carries an `nse_url` field pointing at that stock's
quote page (`https://www.nseindia.in/get-quotes/equity?symbol=<SYMBOL>`)
— all patterns below start from that URL.

Every browser call goes through the `mac browser` CLI in Bash. Run
`/safari-tab-check` first: `js` / `read` / `navigate` act on the front tab
(often the user's own), so open with `mac browser open --new-window <url>` and
pass `--expect-host nseindia.in` to every front-tab verb. The guard accepts subdomains
(`www.`, `nsearchives.`), and refuses with `{"error": {"code": "blocked", ...}}`
(exit 1) when the front tab is not NSE — re-check `mac browser list_tabs`
rather than dropping the flag. The `js` snippets below run as
`mac browser js --expect-host nseindia.in '<snippet>'`. When done, close only your own tab with
`mac browser close_tab --expect-host nseindia.in`.

---

## 1. Live quote page — price, delivery %, 52wk range

Just open `nse_url` and read the page text directly — no JS needed.

```bash
mac browser open --new-window "<cfg nse_url>"
mac browser read --expect-host nseindia.in text
```

Key fields to look for in the text dump:
- Price block: `As on <DATE> <TIME> IST` — **always check this timestamp**
  before trusting the price/delivery numbers; if fetched before market
  open or right after, it may still be showing the prior session's close.
- `% of Deliverable / Traded Quantity` — same figure as the MTO archive
  file's last column, but live/intraday and available before the archive
  file publishes (archive usually lags by hours after close).
- `Series: EQ` vs `Series: EQST ASM-1` (or similar) — ASM/GSM surveillance
  status is visible here; also watch `Price Band (%)` for circuit-band
  width, which tightens under ASM.

## 2. Corporate Announcements — first-party news, before web search

**Preferred over web search for "did anything official happen today"** —
web search results can be stale, re-dated by aggregators, or surface old
stories as if fresh (hit this exact trap with a Happiest Minds/ITC
Infotech headline that was actually from July, not the day it seemed to
be about). NSE's own feed is the ground truth.

The quote page has an in-page tab bar (`Dashboard | Announcements |
Announcements XBRL | Board Meetings | Corporate Actions | More`) that are
**not separate URLs** — clicking any of them just swaps a panel on the
same `get-quotes` URL. Several elements on the page share the text
"Announcements" (top nav links, footer links) — the one that actually
works is a `div.menu-item` in that tab bar specifically.

```bash
mac browser open --new-window "<cfg nse_url>"
```

```js
Array.from(document.querySelectorAll('div.menu-item'))
  .find(d => d.textContent.trim() === 'Announcements')
  .click();
```

Then read the page — the panel re-renders with a paginated announcement
list (`Showing 1 to 10 of N items`), newest first, each with a
`Broadcast: <DATE> <TIME>` timestamp. Compare the top entry's date against
`prior_news_date` to decide if anything is actually new.

**Do not click the wrong "Announcements"** — a naive `document.querySelectorAll('a,button,li,div').find(t => t.textContent.trim() === 'Announcements')`
tends to match the wrong element (e.g. accidentally lands on "Board
Meetings" instead, or a nav link that navigates away). Scope the selector
to `div.menu-item` specifically.

## 3. Full-text announcement reading

Announcement rows link to a PDF (`.../corporate/<filename>.pdf` on
`nsearchives.nseindia.in`). To actually read one instead of just the
one-line summary:

```bash
curl -sL -A "Mozilla/5.0" "<pdf_url>" -o /path/to/scratchpad/file.pdf
```

Then use the Read tool with `pages` on the downloaded PDF (max 20 pages
per call). Confirmed working for reading a full AGM transcript this way.

## 4. Security-wise Archives — historical delivery-% backfill

For backfilling `delivery_data` beyond what the daily MTO archive file
gives (one day at a time) — a real historical series with 1D/1W/1M/3M/
6M/1Y/5Y/Custom range buttons.

```bash
mac browser navigate --expect-host nseindia.in "https://www.nseindia.in/report-detail/eq_security"
```

The symbol field is `#hsa-symbol`, an autocomplete input. A plain
`.value = ...` assignment does **not** fire React's change handler — must
use the native property setter:

```js
const el = document.getElementById('hsa-symbol');
const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
setter.call(el, '<SYMBOL>');
el.dispatchEvent(new Event('input', {bubbles: true}));
```

Then click a range button (`1M` etc. — `textContent` matches exactly):

```js
Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === '1M').click();
```

**Known flaky:** this autocomplete field sometimes doesn't retain the
typed value on the first attempt (value reads back empty immediately
after setting it) for reasons not fully diagnosed — possibly a timing
issue with the page's own React state. If `el.value` reads back empty
right after setting it, retry once; if it still fails, either have the
user type/select it manually (they can screenshot the filled state back
to you) or fall back to the daily-archive-loop method (§5) instead of
fighting the UI further.

Once populated, `mac browser read --expect-host nseindia.in text` returns the table as plain
tab-separated rows: `SYMBOL SERIES DATE PREV_CLOSE OPEN HIGH LOW LAST
CLOSE VWAP QTY TURNOVER TRADES DELIV_QTY PCT`. Parse directly — no HTML
needed. Watch for a separate `BL` (block deal) series row mixed into the
same table on days a block deal happened — it has `-` for deliverable
qty/pct and a tiny trade count (e.g. `19`); skip it when computing
delivery-data rows, but it's useful as independent confirmation of a
block deal's exact price/size/date.

## 5. Quarterly results filing — Integrated Filing (post-Mar-2025)

For a company's actual quarterly P&L (revenue, PAT, EPS — Step 5b-i's
`quarterly_results` table), do **not** use the old "Financial Results"
page (`companies-listing/corporate-filings-financial-results`) for any
quarter ended March 2025 or later — a banner on that page says so
explicitly, and it will only show older filings or unrelated companies.
Results for March 2025 onward moved to a separate page:

```bash
mac browser navigate --expect-host nseindia.in "https://www.nseindia.in/companies-listing/corporate-integrated-filing?integratedType=integratedfilingfinancials"
```

The company field is a typeahead, same native-setter pattern as §4's
`#hsa-symbol` (a plain `.value =` assignment won't fire React's change
handler):

```js
const el = document.querySelector('input[aria-labelledby="EQcompanyWrap"]');
const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
setter.call(el, '<SYMBOL>');   // e.g. "THANGAMAYL" — short symbol worked; full company name did not reliably trigger the filter
el.dispatchEvent(new Event('input', {bubbles: true}));
```

**Same flakiness as §4's `#hsa-symbol` field, worse in practice:** even
after the dropdown suggestion visibly appears (`.tt-suggestion` /
`[role="option"]`, e.g. `"Thangamayil Jewellery Limited\nTHANGAMAYL"`),
clicking it does not reliably apply the filter — the results table can
still show "Displaying 1-20 of 24190 records" (unfiltered, all companies,
today's broadcasts) after the click registers with no error. Confirmed
working once per session on the first attempt with the short symbol
(`"THANGAMAYL"`, not the full company name); re-typing after navigating
away and back did not re-filter cleanly. If a second attempt doesn't
filter, don't keep re-trying variations — either accept the first
successful read from earlier in the session, or fall back to a plain web
search / asking the user to confirm the figures from the exchange filing
directly.

Once filtered, each row is one quarter's filing: `SYMBOL | COMPANY NAME |
QUARTER END DATE | TYPE OF SUBMISSION | AUDITED/UNAUDITED |
CONSOLIDATED/STANDALONE | Details | XBRL | BROADCAST DATE/TIME`. The
`Details` link opens a rendered iXBRL HTML page — read it directly with
`mac browser read --expect-host nseindia.in text`, no PDF/HTML parsing needed:

```bash
mac browser navigate --expect-host nseindia.in "<Details link href>"
mac browser read --expect-host nseindia.in text
```

**Figures are reported in lakhs, not crore** — the page states this
explicitly (`Level of rounding used in financial results: Lakhs`). Divide
every rupee figure by 100 before writing to `quarterly_results.revenue_cr`
/ `pat_cr` (e.g. `Revenue from operations: 2,66,245.00` lakhs = ₹2,662.45
Cr, not ₹26,624 Cr — hit this exact off-by-10x error live once already,
logged from a web-search snippet that apparently dropped a digit rather
than converting units). `report_date` is the filing's "Date of board
meeting when results were approved" field, not the broadcast timestamp
(the two are usually the same day but the board-meeting date is the
authoritative one). EPS is under "Basic earnings (loss) per share from
continuing and discontinued operations."

## 6. Daily archive file loop (fallback / primary for automation)

More reliable for scripted/repeated backfill than the Safari UI above —
no browser needed, just direct HTTP. Loop backwards from yesterday,
skipping weekends/holidays silently (no row = no file that day):

```python
url = f"https://nsearchives.nseindia.in/archives/equities/mto/MTO_{d.strftime('%d%m%Y')}.DAT"
req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
```

Match `fields[0] == "20" and fields[2] == symbol` (symbol = `yf_ticker`
with `.NS` stripped). Same-day file is typically **not yet published**
during market hours or shortly after close — expect 404 for "today," fall
back to the live quote page (§1) for a same-day reading instead.

**Note:** direct `urllib.request` calls to nseindia.in can occasionally
be blocked/rejected depending on session state — if the archive fetch
fails outright (not just 404-not-yet-published), fall back to Safari
(§1/§5-via-UI) rather than retrying the same blocked request.

## 7. Market-wide top gainers/losers

`https://www.nseindia.in/market-data/top-gainers-losers` — GAINERS/LOSERS
toggle plus an `<select id="index0">` dropdown (options: NIFTY 50, BANK
NIFTY, NIFTY NEXT 50, Securities > Rs 20, Securities < Rs 20, F&O
Securities, All Securities — no Nifty 500). Defaults to NIFTY 50.

```bash
mac browser open --new-window "https://www.nseindia.in/market-data/top-gainers-losers"
# switch tabs via JS (elements aren't <button>, match by text):
mac browser js --expect-host nseindia.in "Array.from(document.querySelectorAll('*')).find(e => e.children.length===0 && e.textContent.trim()==='LOSERS').click()"
# switch index scope: option elements have EMPTY value attrs (text-only
# options), so .value=… silently no-ops — must set selectedIndex instead.
# "All Securities" is index 7: Select Index(0), NIFTY 50(1), BANK NIFTY(2),
# NIFTY NEXT 50(3), Securities > Rs 20(4), Securities < Rs 20(5),
# F&O Securities(6), All Securities(7).
mac browser js --expect-host nseindia.in "const s=document.getElementById('index0'); s.selectedIndex=7; s.dispatchEvent(new Event('change',{bubbles:true}));"
mac browser read --expect-host nseindia.in text
```

Table caps at 20 rows (top 20 gainers/losers for the selected scope). No
"Nifty 500" scope exists on this page — closest broad-market option is
"All Securities" (includes illiquid small-caps that can show ±20% circuit
moves, unlike the large-cap-only NIFTY 50 default).

## 8. Trading holiday list — annual refresh source

`stock_tracker/utils/trading_calendar.py`'s `NSE_HOLIDAYS_<YEAR>` dict is
hand-maintained and needs re-verifying every January (see the module's
`YEAR` staleness check). Use NSE's own live holiday-master API rather than
a circular PDF or a broker's calendar page:

```bash
mac browser open --new-window "https://www.nseindia.in/api/holiday-master?type=trading"
mac browser read --expect-host nseindia.in text
```

Unlike most `nseindia.in` API endpoints (see gotcha below), this one
returns plain JSON straight from Safari, no panel-click needed — but it's
still Akamai-gated behind a real browser session, so it must go through
Safari, not a bare `requests.get()`. The response is keyed by segment
(`CM`, `FO`, `CD`, `MF`, `COM`, ...) — **use `CM`** (equity Capital
Market), the segment `trading_calendar.py` actually governs; the other
segments' lists differ slightly (e.g. `COM`/commodity has more entries).
Weekend-only holidays in the live list (falls on a Saturday/Sunday) don't
need adding to the dict — `should_skip()` already catches those via the
weekday check — only add entries that fall on a weekday.

The API can keep serving the old year until late December or later (it still
returned 2026 on 2026-12-26). Next year's list comes out first as a
circular, "Trading holidays for the calendar year <YEAR>", from department
`CMTR` (2027: NSE/CMTR/78111, 2026-12-22): find it with
`/api/circulars?dept=CMTR&from_date=DD-MM-YYYY&to_date=DD-MM-YYYY` from an
nseindia.in tab, then read the PDF it links.

## 9. General gotchas

- NSE's site is Akamai-protected — hitting internal API endpoints
  directly (even same-origin `fetch()` from injected JS) tends to
  404/503. Always drive the actual page UI, don't try to shortcut to the
  backing API.
- Live pages return large amounts of duplicate boilerplate (nav, footer,
  index tickers) in `mac browser read --expect-host nseindia.in text` — the useful data is
  always in the middle, anchored by an `As on <DATE>` or `Broadcast:
  <DATE>` marker. Search for those anchors rather than assuming a fixed
  position in the dump.
- For any per-symbol page, the URL itself (`get-quotes/equity?symbol=X`
  or `get-quote/equity/X/...`) already carries the symbol — no need to
  interact with a search box just to load a stock's own quote page.
