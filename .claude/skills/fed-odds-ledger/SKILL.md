---
name: fed-odds-ledger
description: Pilot (to 2027-01-27) of a gated, scored forecast ledger for Fed questions, run beside /fed-rate-hike-odds and not instead of it. One script collects the numbers, takes Kalshi as the baseline and stops if nothing moved; otherwise judge only what moved. Use when asked to "run the fed ledger", "fed odds ledger", "forecast ledger", or "score the ledger pilot". For the full causal read or a plain "what are the Fed odds", use /fed-rate-hike-odds.
user-invocable: true
allowed-tools: Bash(uv run python scripts/forecast_ledger.py *)
updated: 2026-12-24
---

# Fed odds ledger (pilot, task:816b0fce)

Do not read the Fed graph, its `watch_next` or `docs/graph_run_card.md` for a
ledger run: the pilot tests whether a run can do without them.

## 1. Run the gate

```bash
uv run python scripts/forecast_ledger.py run
```

- `unchanged`: say so in one line with the run number. **Stop.**

- `incomplete`: an input failed or is stale and nothing else moved, or Kalshi
  gave no price at all (`reasons` may then list news). Report `errors`
  and rerun once. Still incomplete: say what is unknown and stop. Never call it
  unchanged.

- `judge`: go to step 2, within 2 hours (the script refuses a stale baseline).

## 2. Judge only what moved

Read `reasons`, and open a primary source only for those items. The baseline
already holds what the market knows, so ask one question: **does this say
something the price has not taken in?** Usually it does not; keep the baseline.

```bash
uv run python scripts/forecast_ledger.py judge RUN --question TICKER \
    --override 80 --reason "one reason, with its source" --falsifier "one dated test"
uv run python scripts/forecast_ledger.py judge RUN --keep-rest
```

Every question in the run needs a judgment, or the next run compares with an
older one. Never override to look active: overrides are what gets scored.

If a surprise needs a causal explanation, say so and offer
`/fed-rate-hike-odds`; do not explain it from memory.

## 3. Report to the user

A table of question, baseline, override and reason, then what opened the gate.
No vault note, no `watch_next` row, no calendar entry.

## Scoring the pilot

`uv run python scripts/forecast_ledger.py report` gives gate counts, the Brier
score of overrides against the baseline (lower is better) and
`unchanged_runs_to_audit`: for each, read the Fed graph rows recorded within 12
hours and note any news the gate missed.

- Read cost against the graph skill: `uv run python scripts/skill_read_cost.py --since 2026-12-24`.

- `scored_questions` is the sample size. With five questions it cannot settle
  accuracy; the pilot can only settle cost and missed news.

- Known blind spots: PPI, retail sales, claims and GDPNow are not on the event
  list, so they open the gate only through prices or headlines. Regional Fed
  presidents are seen only when 5 or more outlets carry the story.
