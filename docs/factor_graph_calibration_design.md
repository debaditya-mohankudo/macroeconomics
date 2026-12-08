# Factor-graph weight calibration — design sketch

Design for task:cf27b6fa. Sketch only — no fitting has been run; see
"Readiness" below for why.

## Problem

`scripts/factor_graph.py`'s `WEIGHT = {"high": 2.0, "medium": 1.2, "low": 0.6}`
is a hand-guessed confidence-to-weight mapping (see the
`ontology-factor-graph-inference` concept). It is the only place edge
confidence turns into a number; every conditional factor in `build()` reads
it as a module-level global (`factor_graph.py:71`). Nothing today checks it
against what stocks actually did afterward, even though
`factor_snapshots.db` already backfills `ret_1d/5d/20d` per snapshot for
exactly that purpose.

## What's being fit

Confirmed in grooming: there is no per-edge weight in the model, only the
three tier scalars. So the fit target is those **3 numbers**
(`w_high, w_medium, w_low`), not a per-edge table. Low dimensionality is a
feature here, not a limitation to route around — it's what makes a fit
plausible on a handful of pooled rows instead of needing hundreds.

## Training signal & pooling (decided 2026-09-22)

- **Pooled across all tracked stocks**, not fit per-graph. Per-graph is
  infeasible at ~1 snapshot/stock/week; pooling assumes a "high-confidence"
  edge means roughly the same thing in the ORCL graph as in the Thangamayil
  graph. That assumption is unverified — it's recorded as a risk on the task
  and the evaluation step below (residuals-by-slug) is how it gets checked,
  not just asserted.
- **Target: `ret_5d`.** Not `ret_1d` (too noisy — single-day moves swamp any
  thesis signal) and not `ret_20d` (correct in principle, slowest to
  populate). `ret_5d` is the stated middle ground.
- **Readiness gate:** as of 2026-09-22, 0 of 9 snapshot rows have a filled
  `ret_5d` (earliest `as_of` is 2026-09-16; `ret_5d` needs 5 trading days
  past `as_of`, so the first fills land within the next few sessions — check
  with `uv run python scripts/factor_graph.py backfill` then `history`). This
  design assumes at minimum **~15-20 filled `ret_5d` rows** before running
  the actual fit — few enough that overfitting 3 parameters to noise is the
  dominant risk otherwise. Below that, the fit step is a no-op and the
  right move is to keep taking snapshots and re-check readiness, not to fit
  early on too little data.

## Fitting procedure

With only 3 parameters, prefer a **direct search over the existing BP
pipeline** rather than a proxy model (e.g. logistic regression on raw
evidence vectors) that would abandon the graph structure BP already encodes:

1. For each pooled row `r` (a stored snapshot with evidence `e_r`, graph
   `g_r`, target `target_r`, and a filled `ret_5d_r`):
   - `y_r = 1 if ret_5d_r > 0 else 0` (direction; magnitude-weighted loss is
     a possible refinement once there's enough data to support it, not the
     first cut).
2. Loss for a candidate `w = (w_high, w_medium, w_low)`:
   `L(w) = sum_r  binary_cross_entropy(y_r, bp(build(g_r, ids_r, weights=w), e_r)[target_r])`
   — i.e. re-run BP per row per candidate, which is cheap (BP converges in
   under 50 iterations on graphs this size per the existing `infer` output).
3. Optimize `L(w)` with `scipy.optimize.minimize` (Nelder-Mead — the loss is
   not analytically differentiable through the loopy-BP fixed point) over a
   bounded region, e.g. each weight in `[0.1, 4.0]`, seeded at the current
   defaults `(2.0, 1.2, 0.6)` so the optimizer's first evaluation reproduces
   today's numbers exactly.
4. **Leave-one-slug-out cross-validation**, not leave-one-row-out: multiple
   snapshots from the same stock are correlated (shared graph, overlapping
   near-term price action), so holding out one *row* from a slug that keeps
   other rows in the training set leaks information the way it wouldn't for
   an unrelated stock. Fold boundary = slug. Report mean held-out loss for
   the fitted `w` vs. the current default `w` on the same folds — the fit is
   only worth adopting if it beats the default out-of-fold, not in-sample.

## A schema conflict this design surfaces

`factor_snapshots` has `UNIQUE (slug, as_of, evidence_json)` —
**`weights_json` is not part of the uniqueness key.** `record_snapshot` uses
`INSERT OR IGNORE`, so re-running `snapshot` for a `(slug, as_of)` that's
already stored with the *same evidence* but *different weights* silently
no-ops (`rowcount == 0`, "already stored") rather than recording a second,
comparable row. This means the naive plan — "run the fitted weights through
`snapshot` and diff against the existing hand-guessed-weight row" — does not
work as-is against production data.

Two ways to resolve it, either is fine, but pick one before the prototype
script (resolution item 3):

- **(a) Schema migration:** add `weights_json` to the UNIQUE constraint
  (`UNIQUE (slug, as_of, evidence_json, weights_json)`). Matches the existing
  invariant that `weights_json` is "the only record of which edge weights
  produced" a row — promoting it into the key makes that literal. Low risk:
  existing rows keep their current uniqueness (weights are currently always
  the module default, so no existing row's dedup behaviour changes), but
  needs a migration path for the one already-populated `factor_snapshots.db`.
- **(b) Separate comparison path:** write fitted-weight snapshots into a
  parallel table (e.g. `factor_snapshots_calib`) with an identical shape,
  never touching the production table or its dedup semantics at all. No
  migration, but two tables to keep in sync shape-wise, and `history`/
  `backfill_outcomes` would need a `--table` option or a duplicate.

Leaning **(a)** — it keeps one source of truth and the fix is small — but
this is a real decision for whoever implements resolution item 3, not
pre-empted here.

## `build()` needs a `weights` parameter

Also confirmed in grooming: `build()` reads the `WEIGHT` global directly.
The fitting loop in step 2 above requires calling it with a candidate table
without mutating the module constant other in-process callers (the CLI's
`infer`/`check`/`snapshot` commands) rely on. Concretely:

```python
def build(g, ids, weights=None):
    weights = weights or WEIGHT
    ...
    w = np.array([weights.get(e.get("confidence"), 1.2) * (1 if e["sign"] == "+" else -1) for e in usable])
```

A default-arg change, backward compatible with every existing call site.
This is resolution item 3 on the task now (renumbered) and should land
before the prototype script, not as part of it — it's a one-line,
independently testable change.

## Prototype script shape (`scripts/factor_graph_calibrate.py`)

```
fit      -- pool rows with filled ret_5d from factor_snapshots.db,
            run the leave-one-slug-out search above, print the fitted
            w plus held-out loss vs. default-weight held-out loss
apply    -- given a fitted w (json), re-run snapshot() for every pooled
            (slug, as_of, evidence) row against the resolved schema
            path (2a or 2b above), producing comparable rows
```

`fit` is read-only against `factor_snapshots.db` (never writes). `apply` is
the only place new rows get written, and only after a human looks at the
`fit` output and decides the held-out improvement is real, not noise from
9-20 rows.

## What this task is NOT doing yet

- Not fitting per-edge weights (no such concept exists in the model).
- Not weighting the loss by evidence-node count, confidence spread, or
  anything beyond direction-of-`ret_5d` — a magnitude-aware loss is a
  reasonable follow-up once there's enough data that direction-only fitting
  stops being the binding constraint.
- Not touching `unset`-confidence edges' fallback (233 of ~3500 edges;
  currently folded into "medium" via `dict.get`'s default) — leave that
  behaviour as-is for the first fit; revisit only if it turns out to matter.
