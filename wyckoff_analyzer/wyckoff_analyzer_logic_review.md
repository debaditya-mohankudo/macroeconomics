# Wyckoff Analyzer — Logic Review

**Scope:** `wyckoff_analyzer/wyckoff_accumulation_analyzer.py` (~1990 lines) — the
detector chain, phase classification, scoring, and reconciliation logic. Reviewed
against `CLAUDE.md`'s documented design decisions and the pinned test suite
(`tests/test_detectors.py`, `tests/test_harness.py`, `tests/test_violation_vs_spring.py`,
`tests/test_cache.py`) on the frozen HAPPSTMNDS.NS fixture.

**Verdict:** the codebase is in good shape. Several real bugs are already fixed and
pinned by characterization tests (self-inflating volume ratios, the spring/violation
threshold collision, the accumulation/distribution contradiction). This review found
one further bug of the same shape that had not yet been fixed, plus two smaller
issues worth knowing about. A fix for the main bug is included and verified against
the existing suite plus new regression tests (see `wyckoff_accumulation_analyzer.py`
and `tests/test_acc_frame_bounding.py` in this delivery).

---

## What's already solid

- **`compute_metrics`** correctly shifts `vol_avg`/`range_avg` by one bar so a climax
  bar doesn't inflate its own denominator (`.rolling(...).mean().shift(1)`). Verified
  against `test_vol_avg_excludes_own_bar` / `test_range_avg_excludes_own_bar`.
- **`classify_phase`**'s spring-vs-violation split correctly shares one threshold pair
  (`SPRING_MAX_BREAK`, `SPRING_RECOVER_BARS`) and counts unrecovered bars consecutively
  from the tail of the series, so an old, already-recovered breach can't contaminate
  today's read. Verified against `tests/test_violation_vs_spring.py` (12 boundary
  cases) and `test_harness.py::test_walk_forward_reproduces_known_sequence`.
- **`reconcile()`** correctly resolves the case where both an accumulation and a
  distribution structure are detected on the same data: whichever climax (SC or BC) is
  more recent anchors the live `verdict`, and the other is reported as `superseded`
  history rather than contradicting it. Verified against
  `test_accumulation_and_distribution_do_not_contradict`.
- **Distribution-side bounding** (`dist_frame = df.iloc[:sc_idx]` when the BC precedes
  the SC) correctly stops `detect_sow`/`detect_lpsy`/etc. from reaching into bars that
  belong to a *newer* accumulation structure. Verified against
  `test_sow_does_not_cross_into_later_structure` and
  `test_bounding_is_what_prevents_the_crossover`.
- **UTAD's volume ceiling** is now actually enforced (previously documented-but-dead),
  verified against `test_utad_respects_volume_ceiling`.

---

## Finding 1 (fixed in this delivery): accumulation-side bounding was asymmetric

**Where:** `run_detectors()`, `wyckoff_accumulation_analyzer.py` (was lines ~1651–1708).

The distribution-side fix above is a specific case of a general rule the code already
states in its own comment: *"A structure may not claim bars belonging to a later
structure."* That rule was implemented in only one direction.

- BC before SC (distribution older) → distribution detectors bounded to
  `df.iloc[:sc_idx]`. **Implemented and tested.**
- SC before BC (accumulation older, i.e. the stock accumulated, broke out, and only
  later started distributing) → accumulation detectors (`detect_ar`, `detect_sts`,
  `detect_spring`, `detect_sos`, `detect_lps`, `detect_buec`) ran against the full,
  unrestricted `df`. **Not implemented, not tested.**

### Why this matters

1. `classify_phase`'s Phase E check (`df.tail(10)` all closing above the old AR high,
   ≥3 of the last 10 bars bullish with `vol_ratio > 1.0`) can be satisfied by the BC
   bar itself — a Buying Climax is by definition a high-volume bullish bar. Left
   unbounded, this can report **"Phase E — Confirmed Markup, 95% confidence"** at the
   exact moment a stock is topping into distribution — the worst possible time for
   that signal.
2. `detect_spring` and `detect_sos` search forward from the AR with no upper bound, so
   a shallow dip-and-recover or a strong rally *after* the BC — i.e. inside the new
   distribution episode — can be misread as a Spring or a Sign of Strength belonging
   to the old accumulation structure.
3. Per `CLAUDE.md`, `result["phase"]`/`result["score"]` are "a published contract" —
   the `happiest-minds-tracker` skill reads them directly rather than the reconciled
   `verdict`. Because those fields come from the unbounded accumulation pass, that one
   documented external consumer could receive a stale "still accumulating / markup
   confirmed" signal even while `verdict.bias` correctly says `"distribution"`.

### Reproduction

A synthetic frame with `detect_sc`/`detect_bc` pinned to fixed indices (SC at bar 50,
BC at bar 300) and a single "trap" bar at bar 320 — 20 bars *after* the BC, shaped like
a classic spring-then-SOS (shallow low, fast recovery, then a sustained breakout on
50× volume) — is picked up by the unpatched code as a Spring belonging to the SC-50
structure:

```
=== ORIGINAL (unpatched) ===
sos: None
phase_info: ('C', 'Phase C — Spring / Shakeout Detected', 75)
```

That "spring" is 20 bars past the BC — it belongs to the newer, already-distributing
structure, not the old accumulation one. After the fix:

```
=== FIXED ===
spring: None
sos: None
phase_info: ('B', 'Phase B — Building the Cause (Multiple STs)', 70)
```

This reproduction is captured as `tests/test_acc_frame_bounding.py` in this delivery.
Three of its five assertions fail against the original code and pass against the
patched copy, confirming the test catches a real, previously-undetected defect rather
than a hypothetical one.

### Fix

Mirror the existing `dist_frame` pattern onto the accumulation side:

- Compute both `sc = detect_sc(df)` and `bc = detect_bc(df)` up front (previously `bc`
  was computed after the whole accumulation block ran, which is why the asymmetry
  existed — there was no `bc` yet to bound against).
- Introduce `acc_frame = df.iloc[:bc["idx"]]` when `bc["idx"] > sc["idx"]`, otherwise
  `acc_frame = df` (unchanged).
- Pass `acc_frame` to every accumulation-side detector (`detect_ps`, `detect_ar`,
  `detect_sts`, `analyze_phase_b`, `detect_spring`, `detect_sos`, `detect_lps`,
  `detect_buec`) instead of `df`.
- Pass `acc_frame` (not `df`) into `classify_phase`, so its `tail(10)` / latest-close
  reads are bounded the same way as the events feeding it — closing the Phase E leak
  described above.

### Regression safety

- The pinned HAPPSTMNDS fixture has BC at bar 248 and SC at bar 430 (BC *older* than
  SC), so `bc["idx"] > sc["idx"]` is false and `acc_frame == df` — **zero behavior
  change** on that fixture. Confirmed: all 63 existing tests pass unmodified against
  the patched code.
- Five new tests in `tests/test_acc_frame_bounding.py` exercise the previously-untested
  SC-before-BC direction and pin the corrected behavior.
- `uv run pytest tests/ -q` → **68 passed** (63 original + 5 new) against the patched
  code.

---

## Finding 2 (not fixed — flagging for a decision): accumulation score doesn't know
about structure violation

**Where:** `accumulation_score()` (lines ~917–955), consumed in `generate_html`'s
"Accumulation Score" card and in `result["score"]`.

`accumulation_score` is computed purely from which historical events exist (SC, AR,
STs, spring, SOS, …) and never consults `classify_phase`'s result. So a report can
legitimately show phase `!` with a red "STRUCTURE VIOLATED — accumulation thesis
invalidated" alert banner right next to an "Accumulation Score: 90/100 — Strong
accumulation" card, because the score reflects historical event quality, not current
structural validity. `verdict["score"]` (from `reconcile()`) has the same gap — it also
doesn't consult the violation state.

This is more an interpretation trap than a wrong-data bug: a careful reader sees the
alert banner and the phase circle showing `!`. But anyone skimming the score card
alone, or any programmatic consumer of `result["score"]`, would not see the
invalidation reflected in the one number they're most likely to key off.

**Not fixed in this delivery** — it's a genuine design decision (does "score" mean
"quality of the historical structure" or "current confidence"?) rather than a clear-cut
bug, and the two interpretations lead to different fixes (zero the score on violation,
vs. add a separate "current validity" field). Flagging for you to decide the intended
semantics before changing it.

---

## Finding 3 (minor, not fixed): loose prior-downtrend gate

**Where:** `detect_prior_downtrend()` (lines ~234–253).

```python
has_downtrend = decline > 15 or slope < 0
```

The `or` means a barely-negative linear-regression slope over an 80-bar window (common
in noisy sideways action) is enough to award the "✅ Prior downtrend confirmed" banner
and the +10 "Prior downtrend" score point, even when the actual peak-to-trough decline
is well under the 15% threshold implied by the primary check. Not wrong, just looser
than the headline number suggests — worth knowing if you ever see the banner fire on a
stock that doesn't look like it had a real markdown.

---

## Files in this delivery

- `wyckoff_accumulation_analyzer.py` — patched with Finding 1's fix (accumulation-side
  bounding, symmetric with the existing distribution-side bounding).
- `tests/test_acc_frame_bounding.py` — new regression tests for Finding 1.
- This document.

Findings 2 and 3 are left as-is pending your call on intended semantics; happy to
implement either once you pick a direction.
