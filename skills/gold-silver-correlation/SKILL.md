---
name: gold-silver-correlation
description: Run gold vs. silver correlation + 1-month Monte Carlo extrapolation via scripts/gold_silver_correlation.py, and report it as an explained signals summary (what each number means, not just the raw print). Use when asked to "run the gold/silver correlation", "check gold vs silver", or similar.
user-invocable: true
updated: 2026-10-04
---

# Gold vs Silver Correlation

Thin wrapper around `scripts/gold_silver_correlation.py` — pulls ~1y of
daily GLD/SLV prices (spot bullion proxy, not futures — see below), computes
correlation/vol stats with outlier days excluded, runs a 1-month Monte Carlo
extrapolation, and saves a 4-panel chart.

## Steps

1. **Check for an existing note first** — call
   `mac vault read "Market/Commodities/GOLD_SILVER_CORRELATION_YYYY-MM-DD.md"`
   for today's date (a non-zero exit with `Note not found` means no note yet).
   If it returns content, **do not re-run the script** —
   just present that note's content (it's already in the explained-signals
   format below) and stop. Only proceed to step 2 if the read fails
   (note doesn't exist yet).

2. Run from the repo root:
   ```
   uv run python scripts/gold_silver_correlation.py
   ```
   Always use `uv run` — the bare system `python3` has a stale global
   yfinance install that 404s/JSON-decode-errors against Yahoo's current
   API, and lacks matplotlib. `uv run` picks up the locked env from
   `pyproject.toml`.

3. If the run reports `Excluding N outlier day(s)`, that's expected — the
   script z-score-filters (`--outlier-z`, default 6.0) return days before
   computing correlation/vol/the plots, since a single crash-day return can
   otherwise dominate both. Price-history panel still shows raw (unfiltered)
   prices.

4. Read the saved chart (`gold_silver_analysis.png` in repo root, gitignored --
   regenerated each run) via the Read tool and include it in the response.

5. Report results as an **explained signals summary**, not a raw dump —
   each number gets a one-line "what this means" gloss, in this shape:

   ```
   **Correlation**
   - Daily-return correlation: <corr> (strong/moderate/weak)
   - Rolling 30-day correlation: ranges <min>–<max>, currently ~<latest>
     — relationship is [stable / not constant]

   **Ratio**
   - GLD/SLV price ratio today: <ratio> vs. 1y mean <mean> ([which metal]
     has been outperforming recently) — note this is an ETF share-price
     ratio, not the oz-for-oz gold:silver ratio (~<real spot ratio, look it
     up -- don't reuse a remembered figure>), since GLD/SLV don't hold 1 troy oz per share

   **Vol/drift**
   - Gold: <drift> annualized drift / <vol> vol
   - Silver: <drift> annualized drift / <vol> vol
   - Silver swings ~<ratio>x gold's volatility

   **1-month Monte Carlo projection** (21 trading days, 10k paths, corr
   preserved at <corr>)
   - Gold: <price today> → P10/Median/P90 = <p10> / <median> / <p90>
     (<lo%> to <hi%>)
   - Silver: <price today> → P10/Median/P90 = <p10> / <median> / <p90>
     (<lo%> to <hi%>)

   Not a forecast — historical drift/vol/correlation projected forward
   with wide error bars, no macro catalysts (Fed, USD, geopolitics)
   factored in.
   ```

   Glossary (append once, after the summary, so the numbers stay
   legible without re-explaining them every run):

   ```
   P10/P90 = 10th/90th percentile across the 10k simulated paths — P10
   is a bad-but-not-worst-case month (only 1-in-10 draws were worse),
   P90 is a good-but-not-blowout month (only 1-in-10 draws were
   better). Median = the middle outcome, not the average (skewed
   distributions pull the mean above it). Drift = trailing-year
   annualized return extrapolated forward, not a forecast. Vol =
   annualized daily-return std dev — higher vol widens the P10–P90
   band. Correlation preserved at <corr> means the two metals' random
   shocks are linked in the simulation, not run as independent walks.
   ```

6. Save that same summary to the vault so a re-run later today is a
   no-op (step 1):
```bash
mac vault write "Market/Commodities/GOLD_SILVER_CORRELATION_YYYY-MM-DD.md" "$(cat <<'EOF'
---
tags: [market-intel, gold-silver, correlation, daily]
date: YYYY-MM-DD
---

<the explained signals summary from step 5>
EOF
)"
```
   Use today's actual date for both the path and frontmatter.

## Context

This is a statistical read only. For the macro drivers of gold (real
yields, dollar, central-bank buying, the regime question) read
`ontology/gold-price-domain.json`'s `watch_next` and cite it alongside the
numbers rather than re-deriving the backdrop.

## Known limits

- Defaults to `GLD`/`SLV` ETFs, not `GC=F`/`SI=F` futures or `XAU=X`/`XAG=X`
  spot FX tickers — Yahoo no longer serves the latter (404s). GLD/SLV track
  spot bullion closely and avoid futures-roll artifacts, but their
  share-price ratio isn't the traditional gold:silver ratio (GLD ≈ 1/10 oz,
  SLV ≈ 1 oz minus fees) — always caveat the ratio number as noted above.
  Override with `--gold-ticker`/`--silver-ticker` if a specific series is
  needed (e.g. back to futures).
- `--outlier-z` controls exclusion aggressiveness; lower it if a run still
  looks dominated by one or two extreme days, raise it (or drop to 0/disable
  by passing a very high value) to see the raw stats.
- Rolling 30-day correlation swinging 0.6–0.95 across the year is normal
  behavior for this pair, not a data issue — don't over-read a single low
  reading as decorrelation.
