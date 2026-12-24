# Stock Tracker — Diff/Flag, Confidence Score, Checkpoint & Output

> Part of the stock-tracker methodology. Vocabulary: `~/workspace/stock-tracker-mcp/skills/stock-tracker/stock-tracker-domain.json`.
> Invocation, skip rules and the run-sequence skeleton stay in `skills/stock-tracker/SKILL.md`.
> Step references below (`Step 3b`, `Step 6b`, `Precedent P1`, ...) are indexed by the run sequence in SKILL.md, which maps every step to its methodology doc.

## Step 6 — Diff and flag

**`mac stock update_run <slug>`'s `flags` result pre-computes
the mechanical rows below** (price move, Wyckoff phase change/Structure-
Violated/mode-specific notes, fib confluence, swing reset, DMA crossover/
gap-narrowing, delivery corroboration, and the `distribution_watch`
watch-level rules) by diffing this run's computed values against the
prior-state row — no external fetch, no browsing (see `diff_and_flag()` in
`stock_tracker/utils/update_run.py`). Use it as the starting fill for those
rows. It does NOT evaluate the rows below that need external/manual data
this run's mechanical values don't carry — new-news classification,
promoter %/quarterly/analyst/sector-forecast deltas, or the macro-benchmark
FII/DII rotation check — those still need this step's manual synthesis.

Shared rules, apply to every config. **Source** marks whether `update_run`'s
`flags` result already evaluates the row (`code` — trust its output, don't
re-derive) or whether it needs this step's manual synthesis (`manual` —
`diff_and_flag()` has no access to this data):

| Condition | Flag level | Source |
|-----------|------------|--------|
| Price moved >3% day-over-day | `ALERT` | code |
| New `block_deal` news event | `ALERT` — always | manual |
| Wyckoff phase changed | `ALERT` — always | code |
| Phase became `Structure-Violated` | `ALERT` — always | code |
| Promoter % changed vs prior quarter | `ALERT` — always | manual |
| New quarterly result logged (`beat_miss` = `miss` or `beat`) | `ALERT` — always | manual |
| Analyst target price changed >5% vs prior | `ALERT` | manual |
| Volume spike >2× 20-day avg | `WATCH` | manual (not yet in `diff_and_flag()`) |
| New bearish news event | `WATCH` | manual |
| `beat_miss` = `inline` | `WATCH` | manual |
| Close within 1% of a fib level (`distance_pct` ≤ 1) that is also within ~1% of Wyckoff support/resistance | `ALERT` — confluence | code |
| Close within 1% of a fib level with no Wyckoff confluence | `WATCH` | code |
| Swing high/low reset (new extreme printed, levels recalculated) | `WATCH` | code |
| Delivery % ≥10pp above 10-day avg (`delta_vs_avg_pp`) while price is within 1% of a Wyckoff support/resistance or fib level | `ALERT` — corroborated demand at that level | code |
| Price closes through a Wyckoff resistance level or a fib level on delivery % below the 10-day avg | `WATCH` — unconfirmed / speculative move, not corroborated by real accumulation | code |
| New quarter's `inst_delta` (FII+DII combined) > +1pp while current Wyckoff phase reads accumulation, **and** the move isn't just tracking a market-wide FII/DII rotation (see Step 5's macro-benchmark check) | `ALERT` — institutional corroboration | manual |
| New quarter's `inst_delta` < −1pp while current Wyckoff phase reads accumulation or price holds above Wyckoff/fib support, **and** the move isn't just tracking a market-wide FII/DII rotation | `WATCH` — quiet institutional exit despite bullish technical read; promoter % alone may not have moved | manual |
| `crossover_state` = `golden_cross` or `death_cross` | `ALERT` — always | code (the "stronger still if confluent" embellishment is manual) |
| `gap_20_50_pct` moved ≥1pp toward zero (crossover hasn't happened yet, but the gap is closing) | `WATCH` — approaching cross, not yet confirmed | code |
| New `sector_forecasts` row logged with `outlook` = `bearish`, current Wyckoff phase reads accumulation or thesis is `accumulation_watch` | `WATCH` — sector headwind against a bullish stock-level read | manual |
| New `sector_forecasts` row logged with `outlook` = `bullish`, current Wyckoff phase reads accumulation or thesis is `accumulation_watch` | not a standalone flag (context-only) — note as corroboration in `watch_items` (Step 7) | manual |

Mode-specific rules, keyed by `cfg["thesis_mode"]`:

| Mode | Condition | Flag level | Source |
|------|-----------|------------|--------|
| `accumulation_watch` | `Spring` or `SOS` or `UTAD` or `SOW` in wyckoff notes | `ALERT` — always | code |
| `accumulation_watch` | Phase is `Accumulation-C-Unconfirmed` (possible spring, unrecovered) | `WATCH` — not `ALERT`; resolves within a few bars, alerting on entry *and* exit doubles the noise | code |
| `distribution_watch` | Weekly close below `cfg["watch_level"]` on volume > 2× 20-week avg | `ALERT` — Sign-of-Weakness confirmation | code |
| `distribution_watch` | Daily close below `cfg["watch_level"]` (not yet a weekly close) | `WATCH` — first warning, not confirmation | code |
| `distribution_watch` with `accumulation_trigger` | Step 4b advanced the sequence (any step) | `ALERT` — the distribution thesis is being contradicted by price action, always worth surfacing regardless of which step | manual (Step 4b is chart inspection, not a script) |
| `distribution_watch` with `accumulation_trigger` | Step 4b's sequence reached a confirmed LPS | `ALERT` — always, and explicitly ask the user whether to flip `thesis_mode` (see Step 4b) | manual |
| `accumulation_watch`, `cfg["fno"]` | Step 2c `buildup_label` = `short_buildup` on a meaningful move (`\|price_chg_pct\|` ≳1% and `\|fut_oi_chg_pct\|` ≳3–5%), outside expiry week | `ALERT` — leveraged positioning is fighting the accumulation thesis; drag `fno_positioning` in Step 6b | manual (from `update_fno`, not `diff_and_flag()`) |
| `distribution_watch`, `cfg["fno"]` | Step 2c `buildup_label` = `long_buildup` on a meaningful move, outside expiry week | `ALERT` — leveraged positioning is fighting the distribution thesis; drag `fno_positioning` in Step 6b | manual (from `update_fno`, not `diff_and_flag()`) |

A **with-thesis** buildup, `short_covering` / `long_unwinding` / `flat`, or
any PCR shift is **not** a flag — note it in the run output as context, but
`fno_positioning` only ever drags the Step 6b score, it never raises a
corroboration flag or lifts the score (Step 2c).

If no flags triggered → output: **"No material change today."**


---

## Step 6b — Composite confidence score

**The score is a footnote, not the verdict.** Tested on 2026-12-24 against later
returns (236 stored scores, 37 names, August to December 2026), it showed no
useful link: rank correlation -0.13 at 5 sessions, +0.05 at 20, -0.01 at 40, and
the right direction 50% of the time at 20. It records how much of the evidence
agrees with the tracker's framing. Never lead a report with it, never offer it as
a reason to hold, add or exit, and always print it with "not predictive". The
report leads with the investor block (see Output).

A single 0-100 score synthesizing every signal this run touched, for the
*current thesis direction* (`accumulation_watch` = confidence the bullish
setup is real; `distribution_watch` = confidence the distribution/breakdown
read is real) — not a buy/sell recommendation, a read on how well-
corroborated the existing thesis is right now. Run this every time Step 6
runs, not just on a first baseline — the score should move run to run as
new data comes in, same as any other tracked field.

**Do not score from price/technical signals alone.** Price action (Wyckoff,
fib, DMA, VPOC, sector RS) can look decisively bullish or bearish
on its own and still be unconfirmed by disclosed data. Before finalizing a
score, this run must have current values (or an explicit "not available
this run, score is provisional" note) for delivery %
(`prior_delivery`/this run's fetch) and, if a new quarter exists,
shareholding trend (`inst_delta` from Step 5). A technicals-only score is
not an informed score — say so plainly rather than present it as final. See
Precedent P3 (Coforge) in the Precedents section for a worked case where
this correction moved a score from 60 to 50.

This is the tracker's fundamentals-first companion check on the Wyckoff/
fib/DMA/VPOC price-structure read, not a competing model — delivery %,
shareholding trend, quarterly beat/miss and management flags are all
structure-agnostic (disclosed ownership and earnings data, not price/volume
pattern-matching), and the rule above is what keeps them from being
optional color: a phase read that looks clean on price alone still has to
clear this fundamentals check before the score can call itself informed.

`mac stock update_run <slug>`'s `confidence_signals` result
pre-computes the four purely mechanical rows below (fib×Wyckoff confluence,
Wyckoff phase (zero weight, see below), DMA stacking/crossover, VPOC — each already carrying
`weight`/`lean`/`thesis_lean`/`note`, with `lean: null` meaning "no
read, omit from scoring, never average in as neutral") — use it as the starting fill for
those rows rather than re-deriving them from the raw wyckoff/fib/dma/
vpoc results by hand. Everything else in the table below still
needs this step's manual/interactive inputs (delivery, shareholding,
quarterly, sector forecast, management, news, price extension) folded in
before landing on a score. Where the config has a `knowledge_graph`, the
Step 3d `watch_next` read calibrates these manual inputs — chiefly
`price_extension` (a rich multiple / mostly-Hold sell-side listed as a
standing overhang) and `news_sentiment` (telling a fresh catalyst from one
the graph already frames) — it is not a separate scored row.

**Weighted inputs** — not every signal counts equally; weight by how
deterministic/hard-to-fake the underlying data is. Call
`mac stock signal_weight_table` for the canonical
Signal/Weight/Bullish-lean table (13 signals: delivery_vs_confluence,
shareholding_inst_delta, fib_wyckoff_confluence, wyckoff_phase,
quarterly_beat_miss, sector_relative_strength, dma_stacking,
sector_forecast, price_extension, management_flags, vpoc, news_sentiment,
fno_positioning) rather than re-deriving the weights/leans from memory —
it's the same table maintained in `stock_tracker/utils/update_run.py`'s
`SIGNAL_WEIGHT_TABLE`, so this doc doesn't drift from what the tool
returns. Bullish-lean readings are for `accumulation_watch`; invert for
`distribution_watch`.

**The Wyckoff phase does not move the score.** `wyckoff_phase` stays in the
table with weight `zero` and no lean: it describes the chart and supplies the
support/resistance levels. A replay on 92 large NSE stocks (2018-2026, 10,183
readings) found that neither its bullish nor its bearish read separated winners
from losers, so do not raise or lower the score for a phase, a phase change or
the analyzer's own score. `Structure-Violated` is the exception as a *warning*,
not as a score input: it still raises its `ALERT` (Step 6), and the row then
carries a `warning` to state in the run output as a downside risk. The replay's
weak evidence for it (these stocks lagged by 2.68% over 120 trading days) may be
chance. When a score moves on the first run after 2026-12-24 because this input
was dropped, say so in `confidence_breakdown`; it is not a change in the stock.

**Score direction.** The score measures corroboration of the *current
thesis*. It never measures how bullish the stock looks. Under
`distribution_watch`, bearish evidence **raises** the score. That covers
fresh lows, closes below DMAs, a widening idiosyncratic RS gap, delivery
rising on down days, and an invalidation tier firing. Bullish evidence
lowers it. `update_run`'s `confidence_signals` now returns `thesis_lean`
(`supports` / `against`) next to the raw `lean`, plus a
`score_direction` line. Score from `thesis_lean`. Before writing the
score, check that it moves in the direction the run's own "toward thesis"
evidence points. A run that lists only toward-distribution items and then
lowers a `distribution_watch` score has inverted the scale. The Thangamayil
runs from 2026-10-01 to 10-07 did exactly that: the score went 43 → 31 while
tier 1 fired and the stock made fresh lows. It was re-scored to 66 on
2026-10-07.

When an invalidation tier fires under `distribution_watch`, the thesis has
been *confirmed*, not broken. `bull_case_intact` drops to 0, and the
confidence score should rise or hold, not fall. The score falls only when
evidence turns against the distribution read, for example a closing higher
high on delivery, or the RS gap closing.

`fno_positioning` (Step 2c, F&O-eligible configs only) is asymmetric like
`price_extension`: it scores **zero** unless this run produced a fresh
counter-thesis near-month futures buildup on a meaningful move, and when it
does it can only **drag** the score — a with-thesis buildup never lifts it.
Discount toward omitted during expiry week.

**Scoring method:** this is a qualitative weighted synthesis, not a formula
to compute mechanically — do not invent a fake precision-weighted average.
Walk the table, note each available signal's lean and rough weight, and
land on a score with a one-line rationale for why it's not higher and why
it's not lower (see Precedent P3's writeup for the shape of this). Signals with no
data this run (e.g. no new shareholding quarter) are simply omitted, not
scored as neutral 50 — an omitted input should never quietly drag the
average toward the middle.

**Score bands** (context for interpreting the number, not a mechanical
cutoff):
- **80-100** — strong, multi-domain corroboration (price + delivery/
  shareholding + fundamentals all aligned)
- **60-79** — price action and fundamentals support the thesis; disclosed
  data (delivery/shareholding) is either supportive-but-not-strong or not
  yet available
- **40-59** — mixed/unconfirmed; meaningful signals point opposite
  directions (e.g. strong price move, weak delivery corroboration)
- **20-39** — thesis is actively being contradicted by more than one signal
  domain
- **0-19** — thesis should likely be reconsidered; near-total disconfirmation

Write `confidence_score` (the integer) and `confidence_breakdown` (the
one-line rationale, e.g. `"Coforge 2026-08-09: 50/100 -- strong price/
fundamental catalyst offset by delivery % running below avg on the two
biggest rally days"`) into `thesis_checkpoints` alongside the existing
fields in Step 7 — this is not a separate table, it's part of the same
daily checkpoint row.

This score is diagnostic, same as everything else in this skill — **it is
not a buy/sell signal** (see Hard rules) and should never be presented to
the user as investment advice, only as "how well-corroborated is the
tracker's current framing."


---

## Step 7 — Update thesis checkpoint

**What the flag means, in both modes:** `bull_case_intact` answers "is every
invalidation trigger still unmet?". It is not a view on the thesis. Under
`accumulation_watch` a 0 means the bullish setup broke. Under
`distribution_watch` a 0 means the decline is *confirmed*, so it can sit beside
a high score. Never print it as "thesis intact"; print the `Triggers:` line of
the output template.

- **bull_case_intact = 1** if: no invalidation trigger hit, no adverse promoter news, and (mode-specific) Wyckoff not in Distribution/Markdown (`accumulation_watch`) or price holds above `cfg["watch_level"]` (`distribution_watch`)
- **bull_case_intact = 0** if: `cfg["invalidation_trigger"]`'s condition is met, or major adverse promoter/business news

For a `distribution_watch` config with an `accumulation_trigger` field, a confirmed
LPS (Step 4b) doesn't flip `bull_case_intact` to 1 on its own; it means the
tracker's current framing has been invalidated by price action, which is a
different, more significant event than routine day-to-day noise. Note it in
`watch_items` explicitly (e.g. `"accumulation_trigger reached LPS — thesis_mode
reassessment needed, see 2026-XX-XX checkpoint"`) rather than silently
mapping it onto the existing bull_case_intact field.

### Writing an `invalidation_trigger` that can actually fire

A trigger that cannot fire does not leave the thesis unproven — it reports
"not yet formally invalidated" as "intact" every run, which pins the
confidence score and holds `bull_case_intact` at 1 through a breakdown. Two
rules, both learned the hard way (see the 2026-10-05 trigger audit; hdfcbank
held 52-54 for four runs and thangamayl dismissed four consecutive sub-level
weekly closes):

- **No volume conjunct on the price leg.** Never write "weekly close below X
  *on volume > 2x the 20-week average*". Check the base rate before using
  any volume qualifier: on the tracked names a 2x-average week runs 0-15% of
  weeks, and for a distribution thesis the requirement is backwards anyway
  (see `10-wyckoff.md`). Volume belongs in the trigger as *evidence* —
  "expanding = capitulation, contracting = orderly bleed" — not as a
  conjunct that has to be satisfied.
- **Make confirmation persistence, and say what each tier means.** Write two
  tiers: a *hard* one (any weekly close below the structural level — a
  Spring low, a swing low, the 200DMA band — thesis dead, no qualifier) and
  a *soft* one (two consecutive weekly closes below `watch_level` — stress
  confirmed). A single sub-level weekly close is a warning; two is a
  breached-and-held level.

When a `watch_level` has been closed below on a weekly basis repeatedly, it
is a *broken* level, not a defended one — demote it, move `watch_level` to
the next real structural shelf below, and say so in `watch_level_label`.
Leaving a broken level in `watch_level` is the drift the hard rules forbid.

**Keep `hard_level` in step.** The config's `hard_level` is the hard tier's price
as a number; the investor block measures downside from it. Whenever the hard tier
in `invalidation_trigger` moves, change both together (a test checks that the
number appears in the text). Leave it out when no hard price is set or the tier
has fired and not been re-anchored.

Set `watch_items` to the next concrete thing to monitor. Set
`invalidation_trigger` to `cfg["invalidation_trigger"]` (or a re-derived
version of it if the config's static level has since been superseded by a
new Wyckoff support/resistance read — update the config file too if so,
don't just let the DB and config drift apart).

```python
db = sqlite3.connect(os.path.expanduser("{{cfg.db_path}}"))
db.execute("""
    INSERT OR REPLACE INTO thesis_checkpoints
    (date, bull_case_intact, watch_items, invalidation_trigger, confidence_score, confidence_breakdown)
    VALUES (?, ?, ?, ?, ?, ?)
""", (today, bull_case_intact, watch_items, invalidation_trigger, confidence_score, confidence_breakdown))
db.commit(); db.close()
```

Then write the **`live` block** wholesale with `live_store put <slug>` (the
config JSON no longer carries it; see SKILL.md for the field list) — `as_of`, `wyckoff_phase`, `wyckoff_score`,
`bull_case_intact`, `confidence_score`, `confidence_summary` (the full run
narrative, not one line), `next_watch`. This is the human-readable record
of the run; there is no vault daily note. Regenerate it from scratch each
run rather than editing the prior value.


---

## Output (interactive runs)

Open with the investor block, printed as computed:

```bash
uv run python -m stock_tracker.utils.investor_view <slug>
```

The pre-flight has already run it. Run it again only if this run changed the
price, a trigger level or the checkpoint. Then add one plain sentence: what a
holder would lose if the hard level (or the 52-week low, when no level is set)
were reached, and what the price already assumes. Rules for reading it:

- `Price stress` describes recent price behaviour. It is an untested rule, not a
  forecast, and "easing" does not mean cheap or safe.
- A `STALE` read or a `BROKEN` level comes first: say that the levels need
  re-anchoring before anything is concluded from them.
- "n/a" stays "n/a". Do not fill a missing valuation figure from memory.
- Name a loss-making company, or a P/E well above both peers and its own past,
  as a risk in plain words.
- It is still diagnostic: no buy, sell or position-size advice.

```
<investor block, verbatim>
<one sentence: the loss if the hard level is reached, and what the price assumes>

Price: ₹XXX (+X.X%)  Vol: X,XX,XXX

[ALERT] <only flagged items — omit section if none>

Wyckoff: <phase>  |  Support ₹XXX  Resistance ₹XXX
Fib: <nearest_level> ₹XXX (X.X% away, <direction>)
DMA: 20D ₹XXX (<above|below>)  50D ₹XXX (<above|below>)  200D ₹XXX (<above|below>)  |  20/50 gap X.X%  <crossover_state>
Delivery: XX.X% (X.Xpp vs 10d avg)
VPOC: ₹XXX (<above|below|at>, X.X% away, poc share XX%) <omit if share very low>
Shareholding (<quarter>, may be stale vs today): FII+DII X.Xpp QoQ
Sector forecast (<quarter>, may be stale vs today): <bullish|bearish|neutral|mixed> — <summary>

Earnings (<quarter>): Rev ₹XXXCr (+X% YoY)  PAT ₹XXCr (+X% YoY)  [BEAT/MISS/INLINE vs est]
Next result: ~<next_earnings_date>
Analyst consensus: ₹XXX target  X buy / X hold / X sell  (N analysts)

Next watch: <watch_items>
Triggers: none met | soft met | hard met <distribution_watch: "= decline confirmed">  |  <cfg.invalidation_trigger>

Footnote: evidence agreement with the <accumulation|distribution> framing <confidence_score>/100, not predictive -- <confidence_breakdown>
```

Nothing else. Don't restate the full thesis — that's what the DB
`thesis_checkpoints` history and the config's `live` block are for.

