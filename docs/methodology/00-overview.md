# Stock Tracker — Overview, Config & Prior State

> Part of the stock-tracker methodology. Vocabulary: `~/workspace/stock-tracker-mcp/skills/stock-tracker/stock-tracker-domain.json`.
> Invocation, skip rules and the run-sequence skeleton stay in `.claude/skills/stock-tracker/SKILL.md`.
> Step references below (`Step 3b`, `Step 6b`, `Precedent P1`, ...) are indexed by the run sequence in SKILL.md, which maps every step to its methodology doc.


Thesis monitor for a tracked equity position. Surfaces only what *changed*
since the last run — not a full re-dump. A quiet day is a valid result.

**House rule — context-only signals.** Several signals in this skill
(management/governance, sector RS, sector forecast, fib/DMA/VPOC with no
Wyckoff confluence, delivery % with no nearby structural level) exist to
calibrate confidence in another signal, not to stand alone. Unless a step
says otherwise: no dedicated DB table beyond what's already specified, no
standalone ALERT/WATCH row in Step 6, and no independent effect on
`bull_case_intact` in Step 7. Steps below mark a signal this way with
"(context-only)" instead of re-explaining the rule each time.

**One skill, many stocks.** Everything specific to a ticker (yfinance
symbol, DB path, news search terms, the thesis baseline,
and which watch-level rule applies) lives in a small JSON config, not in
this file. Adding a new tracked stock is one new config file, not a new
skill.

**Prefer the `mac stock` verbs (run through Bash; `mac stock <verb>
--help` gives the arguments) over raw bash/python for the
mechanical steps** where they cover the same ground: `db_init_state(slug)`
replaces Step 0/Step 1's manual config-load + prior-state queries in one
call, and `update_run(slug)` replaces Step 2 (live price fetch + write),
Step 2b's primary delivery-% archive path, Step 4/4a/4c (Wyckoff phase, fib
levels, and DMA/crossover signal, including the "only write if meaningfully
changed" logic), and Step 6's mechanical diff/flag rows in one call.
`update_delivery(slug)` and `sector_relative_strength(slug)` (Step 3b) are
also available standalone. They read configs from this
repo's `stock_tracker/configs/<slug>.json` and write to the same
`db_path` the config declares — same source of truth, just less
boilerplate. Delivery %'s Safari fallback/backfill (Step 2b), news (Step
3), sector-availability probing and forecast (Step 3b/3c), shareholding/
earnings (Step 5/5b), and the thesis checkpoint + `live` block write
(Step 7) still need the manual/interactive steps below — the `mac stock`
verbs don't cover those.


---

## Step 0 — Load config, init DB if needed

```bash
uv run python - <<'EOF'
import json, os

slug = "<slug>"  # substitute the invocation arg
cfg_path = os.path.expanduser(f"~/workspace/stock-tracker-mcp/stock_tracker/configs/{slug}.json")
with open(cfg_path) as f:
    cfg = json.load(f)
print(json.dumps(cfg, indent=2))
EOF
```

Hold `cfg` in context for every step below. `cfg["db_path"]` (expanduser it),
`cfg["yf_ticker"]`, `cfg["news_queries"]`,
`cfg["wyckoff_period"]`, `cfg["thesis_mode"]` (`"distribution_watch"` or
`"accumulation_watch"`), `cfg["watch_level"]` (nullable),
`cfg["invalidation_trigger"]` are all referenced by name below as
`{{cfg.field}}`. `cfg["sector"]` (optional block: `name`, `cyclicality`,
`peer_tickers`, `benchmark_ticker`), `cfg["management"]` (optional block —
see below), and `cfg["accumulation_trigger"]` (optional, `distribution_watch`
configs only) are all nullable/absent-by-default — see Step 3b and Step 4b
respectively for what to do when the latter two are present.

`cfg["management"]` is a static, occasionally-updated block capturing
management/promoter reputation — the kind of thing that doesn't change
day-to-day but matters when weighing how much to trust a bullish setup or
how seriously to take a governance-flavored headline. Shape:

```json
"management": {
    "promoter_group": "TVS Group",
    "track_record": "Long-tenured, professionally run auto ancillary group; no major governance controversies on record.",
    "governance_flags": [],
    "last_reviewed": "2026-08-07"
}
```

`governance_flags` is a list of one-line notes on anything concrete and
dated (a SEBI action, a related-party-transaction concern, an auditor
resignation, pledge-heavy promoter holding, a related litigation) — not
vague reputational vibes. Leave it `[]` if nothing concrete is found; don't
pad it to seem thorough. `track_record` is a short prose summary, not a
score — this is qualitative context, not another flag-triggering number.

(context-only) It calibrates how much weight to put on a bullish/bearish
read — a promoter group with a clean record makes a rally more
trustworthy, one with a history of governance issues makes the same rally
worth more skepticism. Add a
promoter/management-governance search to `cfg["news_queries"]` (Step 3) —
e.g. `"<display_name> promoter pledge OR SEBI OR governance OR related
party"` — so any *new* governance-relevant news still surfaces through the
normal daily news fetch; `management` itself is only revisited occasionally
(update `last_reviewed` when it is), not every run.

**Schema lives in exactly one place:** `~/workspace/stock-tracker-mcp/schema/schema.sql`
— every `CREATE TABLE`, for every table this skill uses, is defined there
once and only once. Nothing below should ever re-embed a copy of it; a
duplicated inline schema is exactly how the DB drifted out of sync with
this file before (missing `vpoc_state`, missing
`thesis_checkpoints.confidence_score/confidence_breakdown` — both existed
in one copy and not the other for a while). Applying it is idempotent
(`CREATE TABLE IF NOT EXISTS` throughout) and adding a new table only ever
means editing `schema.sql`, never touching this skill file.

Preferred path — `db_init_state(slug)` (Step 1 covers this too) applies
`schema.sql` via `stock_tracker.utils.db_init.init_db()` and returns prior
state in one call, so Step 0 and Step 1 collapse into a single `mac stock db_init_state <slug>` call for
routine runs. Only fall back to the manual form below if that call fails:

```bash
cd ~/workspace/stock-tracker-mcp && uv run python -c "
from stock_tracker.utils.db_init import load_config, init_db
cfg = load_config('<slug>')
init_db(cfg['db_path'])  # applies schema.sql, creates the DB if needed
print('DB ready')
"
```

---

## Step 1 — Read prior state

Already covered by Step 0's `db_init_state(slug)` call — its `state` result
*is* the full prior-state bundle (`prior_price`, `prior_wyckoff`,
`prior_fib`, `prior_dma`, `prior_vpoc`, `prior_delivery`,
`prior_shareholding`, `prior_news_date`, `prior_checkpoint`,
`prior_quarterly`, `prior_forecast`, `prior_sector_forecast`), built by
`read_prior_state()` in `stock_tracker/utils/db_init.py`. Nothing further
to run here for a routine pass. Only fall back to a manual per-table
`SELECT ... ORDER BY <col> DESC LIMIT 1` query (see `read_prior_state()`
for the exact query shape per table) if `mac stock db_init_state` fails.

Hold this baseline in context — you'll diff against it in Step 6.

---

## Step 1b — Already-covered gate

Compare `prior_checkpoint.date` against
`stock_tracker.utils.trading_date.effective_trading_date()` — it collapses
pre-open/mid-session/post-close into the one trading day currently fetchable
(see its docstring):

```bash
cd ~/workspace/stock-tracker-mcp && uv run python -c "
from stock_tracker.utils.trading_date import effective_trading_date
print(effective_trading_date(exchange='{{cfg.exchange}}'))
"
```

**Equal** → already checkpointed for the only day there's data for; skip
Step 2 through Step 7 and go straight to output using the stored
`thesis_checkpoints` / `price_history` / `wyckoff_state` / `fib_levels` /
`dma_levels` / `vpoc_state` / `delivery_data` rows (`WHERE date =
'<effective_trading_date>'`). Say so plainly, e.g. *"Already up to date for
2026-08-11 — showing prior checkpoint (confidence 48/100)."*

**Different** → a new session's worth of data exists; run Step 2 onward
normally. (Invocation count and trading-day coverage aren't the same
thing — a fresh call doesn't imply fresh work.)

---

## Step 2 — Fetch live price

**Intraday reads never get written to `price_history`.** A run between
9:15 AM and 3:30 PM IST on a real trading day only has a live/streaming
quote available — not the settled close — so any price fetched in that
window is for conversation/situational awareness only. Report it inline,
but do not call `update_run`/`price_tools write` (or otherwise persist it)
until the session has actually closed and the settled close is fetchable.
This is a different failure than the pre-open/post-close date mislabeling
`effective_trading_date()` already guards against (Step 2's preamble at the
top of this file) — that one is about *which date* a price belongs to; this
one is about *whether* an intraday-hours read should be persisted at all.
`stock_tracker.utils.trading_date.effective_trading_datetime()` already
carries the signal needed to distinguish the two: during the session it
returns `now` itself (its docstring calls this case "live, still moving"),
while a pre-open or post-close run collapses to that exchange's own
session close — i.e. `.time() < market_close(cfg["exchange"])` on its
return value is exactly the write-gate condition (NSE 15:30 IST,
NYSE/NASDAQ 16:00 ET — see `trading_date.EXCHANGES`, task:d4c0016b). Both
`update_run.py`'s `update_price()` and `price_tools.py`'s `write_price()`
now apply this gate directly (task:1fd0c3e1) — mid-session,
`update_price()` still stages the read into `live_quote` unconditionally
but skips the `price_history` write (`written_to_price_history: False` in
its result), and `write_price()` returns `{"written": False, "reason":
"intraday read -- session not yet closed"}` instead of inserting.
`update_run` holds back the `wyckoff_state`, `fib_levels`, `dma_levels` and
`vpoc_state` rows on the same condition and adds a top-level `warning`
(task:4f0512a1). This
step's own manual-fallback discipline (don't call `update_run`/`price_tools
write` mid-session) is now a backstop, not the only line of defense.
(2026-08-20: Paytm's `price_history` row was written with an intraday
₹1,619.40 yfinance snapshot that diverged ₹16 from the real NSE settled
close of ₹1,603.60 — caught only because the user cross-checked NSE's own
quote page after close.)

**Call `mac stock update_run <slug>` for this step** once the
market has closed — it fetches and writes `price_history` (unconditionally)
as part of its single call, along with Steps 4/4a/4c below. Only fall back
to the two commands below if that call fails (non-zero exit) —
`fetch` (yfinance, no DB dependency) and `write` (DB insert, no network
dependency) are separate so a bad/empty quote can be inspected before it's
written:

```bash
cd ~/workspace/stock-tracker-mcp
QUOTE=$(uv run python -m stock_tracker.utils.price_tools fetch "{{cfg.yf_ticker}}")
echo "$QUOTE"
uv run python -m stock_tracker.utils.price_tools write "{{cfg.db_path}}" "$QUOTE" "{{cfg.exchange}}"
```

If `fetch` errors (e.g. wrong Yahoo symbol), stop and surface it rather
than guessing a corrected ticker — see `thangamayl.json`'s note that
`THANGAMAYIL.NS` 404s and `THANGAMAYL.NS` is correct; a wrong symbol should
be fixed in the config, not patched around at runtime.

Compute day-over-day change vs `prior_price.close`.

