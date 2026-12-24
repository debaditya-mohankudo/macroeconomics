# Stock Tracker — Hard Rules & Adding a New Stock

> Part of the stock-tracker methodology. Vocabulary: `~/workspace/stock-tracker-mcp/skills/stock-tracker/stock-tracker-domain.json`.
> Invocation, skip rules and the run-sequence skeleton stay in `skills/stock-tracker/SKILL.md`.
> Step references below (`Step 3b`, `Step 6b`, `Precedent P1`, ...) are indexed by the run sequence in SKILL.md, which maps every step to its methodology doc.

## Adding a new tracked stock

Write `~/workspace/stock-tracker-mcp/stock_tracker/configs/<slug>.json` with the fields
shown in `thangamayl.json` (`distribution_watch` example),
`happiest_minds.json` (`accumulation_watch` example), or `tcs.json`
(`accumulation_watch`, early-stage, large-cap with a `sector` block). No new
skill file, no code changes — `/stock-tracker <slug>` picks it up.

Do the actual price/Wyckoff read first (same as any of these three were
built) — don't scaffold a config with a guessed `thesis_mode`,
`watch_level`, or `baseline_notes` before looking at the chart. An empty
mechanical scaffold (ticker, `db_path`, `news_queries`) is
fine to create ahead of the analysis; the thesis-specific fields are not.
The run's human-readable record lives in the `live` block in the
watch_next DB (a `live_store put` each run, see SKILL.md) and the DB `thesis_checkpoints`
history — there is no vault daily note.

`sector` is optional and stock-cap-agnostic — it's just as valid for a
small-cap as a large-cap, since sector/cyclicality context matters
regardless of size. Add it whenever there's a genuinely comparable set of
peers and a steady benchmark worth diffing against (see Step 3b); skip it
for a stock with no clean sector peers to compare to.

---

## Hard rules

- Do not compute Step 6b's confidence score from price/technical signals alone — check this run's delivery % (and shareholding trend, if a new quarter exists) first, or explicitly mark the score provisional if that data isn't available this run.
- Do not average an omitted signal into Step 6b's score as neutral/50 — a signal with no data this run is left out of the synthesis entirely, not scored as neutral.
- Do not let VPOC move the Step 6b confidence score above what its own weight allows — Zero when the read is unclear/no lean, Low when `poc_volume_share` <0.15, Medium otherwise; never averaged in as neutral.
- Do not re-fetch shareholding if the quarter hasn't changed.
- Do not write an intraday (9:15 AM-3:30 PM IST) price read to `price_history` — a live quote is not the settled close; only persist once the session has closed and the real close is fetchable. Report an intraday price inline if asked, but never call `update_run`/`price_tools write` with it.
- Do not flag ordinary price noise (<3% moves) as alerts.
- Do not issue buy/sell recommendations.
- Do not lead a report with the confidence score or present it as a reason to act: it is a footnote marked "not predictive" (Step 6b). The investor block leads.
- Do not move the hard tier in `invalidation_trigger` without moving `hard_level` in the same edit.
- Do not insert duplicate news rows — check URL and headline against prior state before inserting.
- Do not write a new `wyckoff_state` row if nothing meaningful changed.
- Do not write a new `fib_levels` row unless the swing high/low or nearest-level distance actually moved; do not claim confluence with Wyckoff support/resistance unless the levels are genuinely within ~1% of each other.
- Do not compute a DMA window the fetched history can't support (e.g. a 200DMA on 100 days of data) — report it as `None`, don't fabricate or zero-fill it. If there isn't even enough history for the 20DMA, skip Step 4c entirely and say so.
- Do not write a new `dma_levels` row unless a real 20/50 crossover just happened or the 20/50 gap moved ≥1pp from the prior row.
- Do not fetch delivery % for a BSE-only config (no `.NS` listing) — the NSE archive has no equivalent for BSE-only symbols.
- Do not fabricate `avg_10d_delivery_pct` before at least one real prior row exists — leave it `None` and say so.
- Do not call a rally "corroborated by delivery" unless `delta_vs_avg_pp` is genuinely elevated (≥10pp) AND price is actually within 1% of a Wyckoff or fib level that day — a delivery-% uptick with no nearby structural level is just background context, not a signal.
- For `"fno": true` configs only (non-F&O stocks have no expiry mechanics; if `fno` is unset, confirm against NSE's F&O lot-size list and set it): do not score that day's volume/delivery print as clean corroboration or as a clean unconfirmed-rally flag without first checking `trading_calendar.is_expiry_day()` — an NSE/BSE F&O expiry session (Tuesday/Thursday respectively, monthly expiry stronger than weekly) routinely distorts both, and the correct move is to discount the `delivery_vs_confluence` signal toward omitted, not score it as a drag or a boost.
- Do not characterize a single-session price move (up or down) as stock-specific/idiosyncratic without first checking that same day's Nifty/Sensex % change AND, if a `sector` block exists, that day's sector peer/benchmark % change (reuse the tickers Step 3b's `sector_relative_strength` already pulls -- no new data source needed) — a stock move that's mostly beta to a broad market swing, or to a sector-wide move (e.g. a gold-price or duty-policy shock hitting every jewellery name), reads very differently from a genuinely idiosyncratic one, and the confidence_breakdown should note the delta against BOTH (stock move minus index move, stock move minus sector peers/benchmark move) explicitly. A broad-market-down day where the stock still meaningfully outpaces its own sector peers is NOT explained away by "beta" — that comparison, not the index alone, is what tells idiosyncratic from systematic. Missed on the paytm 2026-09-24 run (index only) and on the thangamayl 2026-09-24 run (checked Nifty/Sensex -1.6-1.9% but not sector peers, which had only fallen -1.0% to -1.8% against the stock's own -4.1% -- caught only after the user asked to check the sector too). Check both proactively at Step 6b, the same way the expiry-day check above is now standing practice.
- Do not run Step 2c (`update_fno`) for a config without `"fno": true`, and do not write a `fno_data` row from an intraday option-chain scrape — only the settled EOD F&O bhavcopy; if it isn't published yet, note the F&O signal as unavailable that run, don't backfill or guess.
- Do not let `fno_positioning` lift the Step 6b score — it is drag-only (like `price_extension`): a counter-thesis near-month futures buildup on a meaningful move can weigh the score down, a with-thesis buildup / `short_covering` / `long_unwinding` / PCR shift is context only and never raises it or fires a corroboration flag.
- Do not read an F&O buildup label or PCR change during expiry week as fresh positioning — near-month OI is dominated by rollover mechanics then; discount `fno_positioning` toward omitted (check `trading_calendar.is_expiry_day()`), same as the delivery expiry caveat.
- Do not claim shareholding-trend corroboration/contradiction against a stale Wyckoff phase — check the *current* phase at the time of the read, not whatever phase was last logged when the prior quarter's filing came in.
- Do not present the shareholding-trend line as same-day-fresh — it updates quarterly and should always carry its filing quarter in output.
- Do not call a multi-session delivery-% trend stock-specific without checking at least one sector peer over the same window (see Step 2b's sector-peer relative-strength check) — a sector-wide delivery-% re-rating can look identical to a stock-specific one until checked.
- Do not force `accumulation_watch` vocabulary onto a `distribution_watch`
  config's read, or vice versa — check `cfg["thesis_mode"]` first.
- Do not let a config's `watch_level`/`invalidation_trigger` silently drift
  from what the DB's `thesis_checkpoints` history actually says — if the
  thesis level moves, update the config file, don't just log a different
  number to the DB.
- Do not gate an `invalidation_trigger`'s price leg on a volume condition
  (`"weekly close below X on volume > 2x 20-week avg"` and anything like
  it), and do not report a volume-vetoed breach as the thesis still being
  intact. Confirmation is persistence — a second consecutive weekly close
  below the level — and volume is read as evidence of the break's character,
  never as a veto on it. For a `distribution_watch` config the old gate was
  backwards outright: a markdown runs on contracting volume. See
  `30-confidence.md`'s "Writing an `invalidation_trigger` that can actually
  fire". Found across 38 configs by the 2026-10-05 audit; the worst cases
  were thangamayl (four consecutive sub-level weekly closes, each logged as
  "the first", `bull_case_intact` held at 1) and hdfcbank (price leg fired
  twice, waved off both times, score pinned 52-54 for four runs).
- Do not report an ongoing breach as a first warning. Check how many
  *consecutive* completed weeks have closed below `watch_level`
  (`compute_weekly_signal`'s `weeks_below_watch`) before writing "first
  weekly close below" into a checkpoint.
- Do not advance `accumulation_trigger.status` past what has actually
  printed on the chart, and do not skip steps in `sequence_required` — a
  promising-looking rally is not an SOS until it closes above range
  resistance on the volume the step calls for.
- Do not flip `cfg["thesis_mode"]` unilaterally, even if `accumulation_trigger`
  reaches a confirmed LPS — flag it and let the user decide (Step 4b).
- Do not fetch or log a sector forecast for a config with no `sector` block —
  same skip condition as Step 3b.
- Do not re-search for sector forecast commentary if the current quarter
  already has a `sector_forecasts` row — quarterly cadence, same discipline
  as Step 5's shareholding fetch.
- Do not fabricate a sector `outlook` when the search turns up no real
  forward-looking commentary — leave the quarter unlogged and say so, rather
  than forcing a `neutral` guess.
- Do not treat a `bullish`/`bearish` sector forecast as a stock-specific
  trigger on its own — it calibrates the existing stock-level flags (Step 6),
  it does not replace them.
- Do not write `quarterly_results.quarter` without passing it through
  `quarter_format.normalize()` first — see that module for why the legacy
  `Q<n>FY<yy>` form silently breaks Step 1's `ORDER BY quarter DESC`.
- Do not write a new `vpoc_state` row unless `vpoc_price` moved by more than
  1% from the prior row (`VPOC_CHANGE_THRESHOLD_PCT = 0.01`) — same "only
  log what changed" discipline as fib/DMA.
- Do not treat the VPOC read as a standalone ALERT/WATCH trigger or let it
  move `bull_case_intact` on its own — weight it by `poc_volume_share`
  (Zero/Low/Medium per Step 6b's table), and it stays context-only, same
  treatment as sector RS (Step 3b).
- Do not treat a `knowledge_graph`'s `watch_next` as a scored signal or a
  standalone trigger — it is context that calibrates the news pass and the
  Step 6b price-extension/news reads (Step 3d), nothing more.
- Do not fold a `knowledge_graph` `watch_next` refresh into the tracker
  run's config/DB commit — it is a separate git commit against a
  git-tracked reference file, and only when this run's findings materially
  diverge from what `watch_next` records. Edit it surgically (no
  `json.dump(indent=2)` reformat) and re-run
  `scripts/merge_graphs.py --validate` after.
- Do not rewrite a `knowledge_graph`'s `nodes`/`edges` during a tracker run
  — a new term is a design decision per the repo `CLAUDE.md` graph
  conventions, not a daily-diff action; a run only ever touches
  `watch_next` (and `meta.as_of`).
