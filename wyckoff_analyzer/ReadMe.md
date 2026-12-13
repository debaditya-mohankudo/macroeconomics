# Wyckoff Accumulation Analyzer

Detects Wyckoff accumulation phases in Indian stocks (NSE/BSE) and generates a self-contained HTML report with an interactive chart, event timeline, and checklist.

---

## What is Wyckoff Analysis?

The Wyckoff method identifies when large institutions (mutual funds, FIIs, hedge funds) are quietly accumulating a stock before a major price markup. It tracks five phases:

| Phase | Name | What's happening |
|---|---|---|
| A | Stopping the downtrend | Panic selling absorbed — Preliminary Support, Selling Climax, Automatic Rally |
| B | Building the cause | Sideways range, secondary tests, supply drying up |
| C | Spring / Shakeout | Final flush below support to shake out weak hands |
| D | Sign of Strength | Breakout above range on high volume, Last Points of Support |
| E | Confirmed markup | Sustained uptrend begins |

---

## Setup

Requires [uv](https://github.com/astral-sh/uv).

```bash
uv sync
```

Dependencies (`numpy`, `pandas`, `yfinance`) are managed via `pyproject.toml` and installed automatically.

---

## Usage

```bash
# NSE stock — default 2-year lookback
uv run wyckoff_accumulation_analyzer.py RELIANCE.NS

# 3-year lookback
uv run wyckoff_accumulation_analyzer.py TCS.NS --period 3y

# Custom output filename
uv run wyckoff_accumulation_analyzer.py INFY.NS --output my_report.html

# BSE ticker
uv run wyckoff_accumulation_analyzer.py 500325.BO --period 1y

# Force re-download (bypass cache)
uv run wyckoff_accumulation_analyzer.py BOSCHLTD.NS --refresh
```

### Arguments

| Argument | Default | Description |
|---|---|---|
| `ticker` | _(required)_ | Stock ticker — append `.NS` for NSE, `.BO` for BSE |
| `--period` | `2y` | Lookback period: `1y`, `2y`, `3y` |
| `--output` | auto-named | Custom HTML output path |
| `--refresh` | `false` | Re-download data, ignoring local cache |

**NSE examples:** `HDFCBANK.NS`, `WIPRO.NS`, `TATASTEEL.NS`, `BOSCHLTD.NS`  
**BSE examples:** `500325.BO`

---

## Output

The analyzer prints a summary to stdout and saves a timestamped HTML report:

```
============================================================
  Wyckoff Accumulation Analyzer  —  BOSCHLTD.NS
============================================================
  ✔ 495 bars  (2024-02-26 → 2026-02-24)
  ✔ SC   2024-05-31  low=28966.85  vol=8.7× avg
  ✔ Spring 2025-04-25  low=27477.06  break=5.1%
  ✔ SOS  2025-07-11  close=36035.90

  📍 PHASE  : D — Sign of Strength / Markup Transition
  🎯 Confidence : 90%
  📊 Score  : 90/100  (Strong accumulation)

  ✔ Report saved → wyckoff_BOSCHLTD_NS_20260224_1800.html
============================================================
```

The HTML report includes:

- Interactive candlestick chart with annotated Wyckoff events
- Trading range overlay (SC low ↔ AR high)
- Event timeline with dates, prices, and volume readings
- Wyckoff checklist (Phase A through D)
- Score breakdown and confidence rating
- Recent volume activity (last 5 bars)

---

## Caching

OHLCV data is cached locally in `.wyckoff_cache.db` (SQLite). Re-running the same ticker + period loads instantly without hitting yfinance. Prices are as traded (split-adjusted, not dividend-adjusted), so levels compare directly with the live close.

```bash
# Inspect what is cached
uv run inspect_cache.py

# Pre-seed cache for multiple tickers
uv run seed_cache.py RELIANCE.NS TCS.NS HDFCBANK.NS --period 3y
```

---

## Serving Reports

```bash
python3 -m http.server 8787
# open http://localhost:8787
```

---

## Scoring

| Score | Label |
|---|---|
| 80–100 | Strong accumulation |
| 60–79 | Moderate accumulation |
| 40–59 | Weak / inconclusive |
| 0–39 | No accumulation detected |

A score below 60 generally means the stock has not gone through a genuine Wyckoff accumulation cycle — missing elements like a deep prior downtrend, a Spring, or adequate secondary tests.

---

## References

- Wyckoff, R.D. (1930) — *The Richard D. Wyckoff Method of Trading in Stocks*
- [StockCharts ChartSchool — Wyckoff Market Cycle](https://school.stockcharts.com/doku.php?id=market_analysis:the_wyckoff_method)
- [Wyckoff Analytics](https://wyckoffanalytics.com)
