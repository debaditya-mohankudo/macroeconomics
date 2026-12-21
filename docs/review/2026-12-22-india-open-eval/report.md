# Does the India-open graph run beat plain GIFT arithmetic?

2026-12-22, task:8f9c8e69. Sessions 2026-10-12 to 2026-12-21.

## Verdict: inconclusive, with no sign of a gain

On 34 mornings with a live GIFT quote, the graph run and "GIFT less the decayed basis" missed the
Nifty open by about the same amount. The regression was clearly worse than both, so replacing GIFT
with a price model is not supported.

- As logged, the graph run was 6.3 points worse than GIFT arithmetic (95% interval: 9.5 better to
  22.9 worse).

- Before the FII-flow correction, which has since been dropped from the skill, it was 0.4 points
  better (11.2 better to 11.0 worse). This is the closer guide to how the skill runs today.

- Sessions needed to detect a 10-point gain (80% power, 5% two-sided): 88 in total for the
  uncorrected call, so **54 more**; 184 in total for the logged call, so 150 more. The 10 points is
  a proposed threshold, not one the user has set.

The skill was not changed.

## Live-GIFT passes (n = 34)

| Method | Mean abs error (pts) | % | Median (pts) | Bias (pts) | Direction right |
|---|---|---|---|---|---|
| Craw: graph run before the flow correction | 48.9 | 0.201 | 38.0 | -32.9 | 88% |
| A: GIFT less decayed basis | 49.4 | 0.201 | 41.5 | -15.3 | 88% |
| C: graph run as logged (primary) | 55.7 | 0.227 | 40.8 | -10.3 | 82% |
| B: regression, six inputs (primary) | 89.5 | 0.365 | 69.0 | -58.5 | 71% |
| No gap | 98.3 | 0.397 | 70.7 | -44.3 | n/a |
| B2: regression, ES and Brent only | 102.2 | 0.416 | 79.6 | -62.4 | 65% |

Paired difference in absolute error (negative = first is better; bootstrap over sessions):

| Pair | Mean (pts) | 95% interval | First is closer |
|---|---|---|---|
| C vs A | +6.3 | -9.5 to +22.9 | 17 of 34 |
| Craw vs A | -0.4 | -11.2 to +11.0 | 18 of 34 |
| C vs B | -33.8 | -56.3 to -12.7 | 27 of 34 |
| A vs B | -40.1 | -64.0 to -17.4 | 25 of 34 |

The graph run's range held the open in 24 of 34 sessions (71%), at a mean width of 143 points.

### The flow trial (8 sessions, 11-09 to 11-25)

| Method | Mean abs error (pts) |
|---|---|
| Craw | 37.8 |
| A | 40.9 |
| C as logged | 66.5 |

The other 26 sessions give 52.3 for the graph run and 52.0 for GIFT, so the trial accounts for the
gap between C and A.

## Overnight passes (n = 15), not comparable with the table above

| Method | Mean abs error (pts), all 15 | The 7 with a GIFT night close |
|---|---|---|
| A: GIFT night close less basis | n/a | 77.3 |
| B: regression | 106.9 | 72.1 |
| C: as logged | 100.5 | 84.1 |
| Craw | 93.5 | 61.9 |
| No gap | 91.9 | 68.5 |

No overnight method, the graph run included, did measurably better than assuming no gap. C vs no
gap: +8.6 points, interval -51.1 to +70.3. The range held the open in 9 of 15 (mean width 198).
The sample is too small to say more.

## Sessions not scored

| Session | Reason |
|---|---|
| 10-23 | The only pass read GIFT at 09:06 with the auction already indicating |
| 10-28, 11-08 (Muhurat), 11-13, 12-08, 12-09, 12-10 | No pass was logged |
| 11-16 | The only pass used the 09:09 auction |
| 12-17 | The only pass was at 09:14, used an indicative open and had no GIFT quote |

10-26, 10-30, 11-12, 12-02, 12-18 and 12-21 have an overnight pass only.

## Method

- **Rules fixed before the full run:** last live-GIFT pass before 09:05 IST, logged central as the
  primary, plain NSE basis for A, and B's six inputs. The pilot had already shown A, C and B2 on 28
  of these sessions, so only B's six-input version was unseen.

- **Opens and closes:** NSE's daily index files. They match yfinance on all 52 shared days;
  yfinance has no bar for 11-08, which gave the pilot a wrong prior close for 11-09.

- **A:** GIFT last less the prior session's bhavcopy basis, decayed by calendar days to expiry. For
  11-03, 11-04, 11-09, 11-12, 11-17 and 11-18 the basis is the one quoted in the row.

- **B:** least squares on moves from the prior NSE close to the pass time in ES, NQ, Brent, Nikkei
  futures, USD/INR and INDA's excess over Nifty. Hourly bars that had closed by the pass time.
  Trained from 2024-09-06 on sessions before each one predicted (518 to 566 of them; see
  `train_n`, `train_from`, `train_to` in `scored.csv`).

- **Keyed table:** each central, range, GIFT level and basis was read against its row, and the
  script confirms that the number occurs in the row's text and that stored bases match the DB.

## Limits

- GIFT levels were typed in by the runs; nothing independent confirms them at the pass time.

- The 10-12 row was stored after the close although it describes an 08:49 pass. Leaving it out
  changes nothing: C vs A becomes +6.6, Craw vs A stays -0.4.

- The ranges logged for 11-20 and 11-25 go with the uncorrected call; the others in the trial go
  with the corrected one, except 11-23, whose range is the row's stated "expected range".

- This scores the opening level only, not the rest of what a run records.

Reproduce: `uv run python scripts/india_open_eval.py` (inputs cached in
`~/project-companion/data/evals/india_open/`).
