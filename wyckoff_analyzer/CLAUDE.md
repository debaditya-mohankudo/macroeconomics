# Wyckoff Analyzer — working notes

Rules-based Wyckoff phase detector for NSE/BSE stocks. Fetches OHLCV via yfinance,
runs deterministic event detectors, emits a self-contained HTML report.

## Layout

- [wyckoff_accumulation_analyzer.py](wyckoff_accumulation_analyzer.py) — the entire
  program (~1700 lines): cache, detectors, scoring, HTML template, CLI.
- [main.py](main.py) — thin shim that calls `main()` in the above.
- [seed_cache.py](seed_cache.py) — bulk-populate the OHLCV cache.
- `.wyckoff_cache.db` — SQLite OHLCV cache, keyed `(ticker, period, date)`. Gitignored.
- `wyckoff_*.html` — generated reports, written to repo root. Gitignored.

## Running

```bash
.venv/bin/python main.py HAPPSTMNDS.NS --period 2y      # cache served if < 1 day old
.venv/bin/python main.py HAPPSTMNDS.NS --refresh        # force re-download
.venv/bin/python main.py HAPPSTMNDS.NS --max-cache-age -1   # accept any age (offline)
.venv/bin/python main.py HAPPSTMNDS.NS --walk-forward 5  # replay history, see stability
```

`--walk-forward` is the tool for validating a detector change: it re-runs the chain
over expanding slices and prints the phase, SC anchor and score as of each date, with
a marker on every state change. A change that improves today's answer while making the
historical sequence noisier is an overfit, and this is how you see that.

Use **HAPPSTMNDS.NS** as the standard test ticker — its 2y cache is kept current and
it exercises every branch (SC, AR, 6 STs, spring, and a stale distribution structure).

`uv run` also works, but `.venv/bin/python` avoids a resolve step.

## Pipeline

`fetch_data` → `compute_metrics` → detectors → `classify_phase` + `accumulation_score`
→ `generate_html`. Orchestrated by `analyze()` (line ~1495).

Accumulation and distribution are detected by **two independent passes** over the same
dataframe and are never reconciled against each other.

## Things to know before changing detector logic

**Detector order matters.** `detect_sc` runs first because `detect_prior_downtrend`
needs the SC index to end its window — otherwise post-SC markup corrupts the
decline measurement. Most downstream detectors take `search_from` indices derived
from the SC/AR, so re-anchoring the SC silently re-derives everything.

**`vol_ratio` and `range_avg` include the current bar.** `compute_metrics` uses a
plain `.rolling(VOL_WINDOW).mean()` with no `.shift(1)`, so a climax bar inflates its
own denominator. On HAPPSTMNDS the SC reads 12.3× when the excluding-self figure is
30.8×. Every volume threshold in the CONSTANTS block is calibrated against the
deflated number — changing to `.shift(1)` requires re-tuning all of them together.

**Verify changes walk-forward, not just on the latest bar.** Re-running detectors on
`df.iloc[:end]` for increasing `end` is the only way to see whether a change makes the
reported phase more or less stable. A tweak that improves today's answer often makes
the anchor jump around historically.

**Look-ahead is deliberate in places.** `detect_sos` requires the next 5 bars to hold
above the AR high; `detect_spring` needs `SPRING_RECOVER_BARS` of future data. Both
therefore cannot fire on the most recent bars. That is confirmation lag, not a bug —
but it means the report's "as of today" phase is not what the tool would have said on
that day in real time.

**Thresholds are absolute percentages, not volatility-scaled.** `SPRING_MAX_BREAK`
(8%), the ±3% `RANGE_TOLERANCE`, the 10% ST proximity — all fixed. They behave very
differently on a low-vol largecap versus a smallcap.

## Design decisions worth knowing

These were bugs; each is now fixed and pinned by a test. Understanding *why* matters
before changing the surrounding code.

**One verdict, not two.** Accumulation and distribution still run as separate passes,
but `reconcile()` collapses them: whichever climax is more recent anchors the live
structure, and the older one is reported as `superseded` history. A structure may not
claim bars belonging to a later structure — when the BC precedes the SC, the
distribution detectors run against `df.iloc[:sc_idx]`. Slicing that way is safe
because `.iloc[:n]` preserves positional indices, so returned `idx` values stay valid
against the full frame.

**A spring and a structure violation are one event.** Both are "price is below the SC
low"; they differ only in what happens next. `classify_phase` shares one threshold
pair — a break stays `C?` (possible spring) while it is both shallower than
`SPRING_MAX_BREAK` and more recent than `SPRING_RECOVER_BARS`, and becomes `!` past
either bound. The price bases differ deliberately: `detect_spring` tests each bar's
**low** (did a shakeout pierce support?), the violation check tests the latest
**close** (is the structure broken now?).

**`result["phase"]` is a published contract.** The `happiest-minds-tracker` skill
imports `analyze()` and writes the phase into a SQLite table, alerting on changes.
`phase`/`score` deliberately remain the *accumulation* reading for backward
compatibility; `verdict` is the reconciled answer and is what new code should read.
Adding a phase letter means updating that skill's `PHASE_LABELS` in the same change.

**Volume thresholds were not re-tuned after the `.shift(1)` fix, on purpose.** The
correction moves extreme bars a lot and ordinary bars barely at all (median vol_ratio
0.668 → 0.652). A "preserve selectivity" re-tune was measured across every cached
ticker and the equivalent threshold ranged from 6.5× to 32×, degenerating entirely on
`^CNXIT`/`^CNXAUTO`, whose volume data is unusable. There is no stable constant to
re-tune to, so the ladder stayed at 5.0/8.0 and the SC anchor was verified unmoved.

## Testing

```bash
uv run pytest tests/ -q          # 63 tests, ~10s
```

`tests/fixtures/HAPPSTMNDS_NS_2y.csv` is a frozen 526-bar slice, committed
deliberately — the SQLite cache is gitignored, rewritten on `--refresh`, and advances
daily, so tests anchored to it would drift on their own.

The detector tests are **characterization tests**: they record what the code does, not
what is provably correct. When a deliberate change moves a golden value, inspect the
diff, confirm it is the intended improvement, and update the constant in the same
commit — the header of `tests/test_detectors.py` says this too. Updating values
reflexively to get a green run turns the suite into a rubber stamp.

Walk-forward tests dominate runtime (~9s of the 10s). Keep `step` at 5 or higher.

## Conventions

- Print statements in `analyze()` are the user-facing progress log; keep the `✔ / ✖ / ⚠`
  prefixes consistent when adding steps.
- The HTML template is a large inline f-string in `generate_html`. Escape braces.
- `fetch_data` raises `WyckoffDataError`; only the CLI boundary in `main()` converts
  that to `sys.exit`. Keep library paths exception-based so batch callers can skip a
  bad ticker.
