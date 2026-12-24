# Stock Tracker — Wyckoff Phase & Accumulation-Trigger Sequence

> Part of the stock-tracker methodology. Vocabulary: `~/workspace/stock-tracker-mcp/skills/stock-tracker/stock-tracker-domain.json`.
> Invocation, skip rules and the run-sequence skeleton stay in `skills/stock-tracker/SKILL.md`.
> Step references below (`Step 3b`, `Step 6b`, `Precedent P1`, ...) are indexed by the run sequence in SKILL.md, which maps every step to its methodology doc.

## Step 4 — Wyckoff phase update

**Call `mac stock update_run <slug>` for this step** (same call
as Step 2 — it covers price, Wyckoff, fib, and DMA in one shot; do not call
it multiple times per run). It runs `fetch_wyckoff()`/`write_wyckoff()` (see
`stock_tracker/utils/update_run.py`) and writes `wyckoff_state` only when
phase/score/support/resistance changed from `prior_wyckoff` (phase changed,
score moved ±10, or support/resistance moved ±2%). There is no manual
fallback for this step — the standalone `wyckoff_anlayzer` project this
skill used to fall back to is no longer maintained; if the tool errors,
stop and investigate rather than hand-rolling the analyzer call.

**Reads that expire.** `Distribution-Invalidated` means price has closed above
the buying-climax high, so the old distribution call is dead (score 0). It is
not a bullish signal. A breakout that falls more than 3% back below the range
top leaves Phase D and appears in the notes as `Failed breakout <date>`. An SOS
is reported only after five closes have held above the range, so a fresh
breakout shows up five sessions late by design.

**`cfg["thesis_mode"]` matters here.** The analyzer is built to detect
*accumulation* structures (SC → AR → ST → Spring → SOS → LPS). For a config
with `"thesis_mode": "accumulation_watch"` (e.g. `happiest_minds`), its
output vocabulary applies directly. For `"thesis_mode": "distribution_watch"`
(e.g. `thangamayl`), the live risk is the opposite of what the analyzer
names — don't force its accumulation labels onto a distribution read.
Instead supplement this step with the config's own watch rule: has price
closed below `cfg["watch_level"]` (see `cfg["watch_level_label"]` for what
that level *is*), and if so, is this the first such weekly close or has the
level been breached and *held*? That, not the analyzer's phase label, is
what `distribution_watch` configs are actually tracking.
`cfg["invalidation_trigger"]` states this precisely per config — read it
rather than re-deriving the rule each run.

**Volume is evidence on a break, never a gate on it.** Do not require
expanding volume to accept a sub-level weekly close. A markdown out of
distribution typically runs on *contracting* volume — supply has already
been absorbed in the range and there is no bid left to generate turnover —
so a "weekly close below X on volume > 2x the 20-week average" rule fires
least often exactly when the distribution read is most correct. On these
names a 2x-average week is a 0-15%-of-weeks event, so the gate is close to
unfirable in practice. Read the volume on a break as *what kind* of break it
is instead: expanding = capitulation/climax character (possible SC),
contracting = an orderly bleed with no bid. `update_run`'s flag does this
for you — it ALERTs on the second consecutive sub-level weekly close
regardless of volume and reports the ratio alongside. See
`invalidation_trigger` in `30-confidence.md` for how to write a trigger that
can fire.


---

## Step 4b — Accumulation-trigger sequence check (`distribution_watch` configs only)

Skip this step entirely if `cfg` has no `accumulation_trigger` key, or if
`cfg["thesis_mode"]` is `"accumulation_watch"` — that mode already has its
own trigger vocabulary via the analyzer's Spring/SOS/LPS events (Step 4).

A `distribution_watch` config's `accumulation_trigger` field names the
*opposite*-direction signal — the sequence that would mean the distribution
thesis is wrong and an entry point is instead forming. It exists precisely
because the Wyckoff analyzer (Step 4) can't detect this: it's built to spot
accumulation structures forming from a downtrend, not to notice one forming
*while a distribution_watch thesis is still active*. This step is manual
inspection, not a script — read the last several weeks of price/volume
(same fetch as Step 2, extended) against `cfg["accumulation_trigger"]
["sequence_required"]`, in order, starting from whichever step
`cfg["accumulation_trigger"]["status"]` says is next:

- `"not_yet_applicable"` → check only for step 1 (has a floor formed — price
  stopped making new lows for multiple weeks, with volume contracting vs.
  the panic/climax volume that's presumably still the most recent extreme).
- `"range_forming"` → check for the next unconfirmed step in
  `sequence_required` (ST, then Spring, then SOS, then LPS) — advance one
  step per run at most; do not skip ahead because a rally looks promising.
  A step only counts once it has actually printed, not while it's still in
  progress (e.g. a rally attempt is not an SOS until it closes above the
  range resistance on the volume the definition calls for).

**If a step advances:** update the config file itself —
`cfg["accumulation_trigger"]["status"]` and append a dated note recording
what was observed (price, volume, which step). This is a config edit, not a
DB write; the config is small enough to be the source of truth for this
field, and rewriting it keeps the next run's starting point correct without
needing a new table.

**If the sequence reaches a confirmed LPS:** that's the point the
`distribution_watch` thesis has been proven wrong by price action. Flag
this prominently (see Step 6) and raise to the user whether
`cfg["thesis_mode"]` should flip to `"accumulation_watch"` and
`cfg["watch_level"]`/`cfg["invalidation_trigger"]` should be rewritten —
don't flip the mode unilaterally, this is a real change in what the tracker
is watching for and the human should confirm it.

**Do not fabricate or backfill a step.** If the last several weeks show
nothing resembling the next step in the sequence, leave `status` unchanged
and say so plainly in the run's output — matching the config's own
`update_instructions`: only log what has actually printed on the chart.

