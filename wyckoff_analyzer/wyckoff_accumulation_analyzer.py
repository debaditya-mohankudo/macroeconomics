#!/usr/bin/env python3
"""
wyckoff_accumulation_analyzer.py
==================================
Comprehensive Wyckoff Accumulation Phase Detector for Indian Stocks (NSE/BSE).
Uses yfinance for OHLCV data and generates a detailed HTML report.

Usage:
    python wyckoff_accumulation_analyzer.py RELIANCE.NS
    python wyckoff_accumulation_analyzer.py TCS.NS --period 3y
    python wyckoff_accumulation_analyzer.py INFY.NS --output report.html

NSE tickers: append .NS  (e.g. HDFCBANK.NS, WIPRO.NS, TATASTEEL.NS)
BSE tickers: append .BO  (e.g. 500325.BO)

Wyckoff Phases Detected:
    Phase A  — Stopping the prior downtrend (PS, SC, AR, ST)
    Phase B  — Building the cause (multiple STs, volume contraction)
    Phase C  — Spring / shakeout (false break below support)
    Phase D  — Markup signs (SOS, LPS, BUEC)
    Phase E  — Confirmed markup / uptrend

Reference: Wyckoff (1930), StockCharts ChartSchool, Wyckoff Analytics
"""

import os
import sys
import argparse
import warnings
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, List, Tuple

import numpy as np
import pandas as pd
import yfinance as yf
import sqlite3

# Anchor to this script's own directory, not the caller's cwd. The MCP
# server imports analyze() in-process and inherits whatever cwd Claude
# Code happened to be running in at the time -- without this, the cache
# DB and HTML reports scatter into unrelated repos (hit live: stray
# .wyckoff_cache.db and wyckoff_*.html files landed in task-framework and
# stock-tracker-mcp itself depending on invocation cwd).
SCRIPT_DIR = Path(__file__).resolve().parent
# This script also runs on its own, so it reads the variable itself rather than
# importing stock_tracker.utils.home.
_HOME = os.environ.get("STOCK_TRACKER_HOME")
OUTPUT_DIR = Path(_HOME).expanduser().resolve() / "data" if _HOME else SCRIPT_DIR
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Appended, so this also resolves when run on its own from this directory.
sys.path.append(str(SCRIPT_DIR.parent))
from stock_tracker.utils.settled_close import fill_latest_close  # noqa: E402

warnings.filterwarnings("ignore")


class WyckoffDataError(RuntimeError):
    """Raised when OHLCV data cannot be obtained for a ticker."""

# ══════════════════════════════════════════════════════════════
# CONSTANTS  (tweak these to calibrate sensitivity)
# ══════════════════════════════════════════════════════════════
VOL_WINDOW          = 20    # bars for rolling average volume
SC_VOL_THRESH       = 2.0   # SC volume ≥ 2× average  (200 %)
PS_VOL_THRESH       = 1.0   # PS volume ≥ 1× average  (100 %)
SOS_VOL_THRESH      = 1.5   # SOS volume ≥ 1.5× average (150 %)
SC_WICK_RATIO       = 0.25  # lower wick ≥ 25 % of total range
SPRING_MAX_BREAK    = 0.08  # spring breaks SC low by at most 8 %
SPRING_RECOVER_BARS = 5     # spring must recover within 5 bars
SOS_CONFIRM_BARS    = 5     # closes that must hold above the AR high before an SOS counts
SOS_RANGE_MULT      = 0.5   # SOS candle range ≥ 0.5× avg range
                             # (volume + sustained breakout are the primary signals)
SWING_ORDER         = 5     # half-window for local extrema
LOOKBACK_BARS       = 40    # bars after SC to search for AR
RANGE_TOLERANCE     = 0.03  # 3 % tolerance for boundary checks
DOWNTREND_WINDOW    = 80    # bars to assess the prior downtrend
DOWNTREND_SLOPE_MIN_DECLINE = 8  # %, slope<0 alone still needs at least this much
                             # peak-to-trough decline -- a barely-negative regression
                             # slope over a noisy sideways window shouldn't award the
                             # downtrend point on its own (see detect_prior_downtrend)
ST_MAX_VOL_RATIO    = 1.0   # ST volume must be ≤ SC volume
DB_PATH             = str(OUTPUT_DIR / ".wyckoff_cache.db")  # SQLite cache for offline runs
CACHE_MAX_AGE_DAYS  = 1.0   # re-download a cache entry older than this. Callers with
                            # different tolerances (an unattended daily run vs. an
                            # offline session) pass their own via fetch_data.
CACHE_VERSION       = 1     # bump when the meaning of cached rows changes; 1 = prices as
                            # traded (split-adjusted only), 0 was dividend-adjusted
BC_VOL_THRESH       = 2.0   # BC volume ≥ 2× average
SOW_VOL_THRESH      = 1.5   # SOW volume ≥ 1.5× average
UPTREND_WINDOW      = 80    # bars to assess the prior uptrend for distribution
DIST_SEARCH_BARS    = 200   # bars after the BC to search for UT / UTAD
UTAD_MAX_VOL_RATIO  = 2.0   # a UTAD is a failed breakout — genuine demand on very
                            # high volume argues for a real breakout instead


# ══════════════════════════════════════════════════════════════
# SQLITE CACHE HELPERS
# ══════════════════════════════════════════════════════════════
def _init_db() -> None:
    """Create the OHLCV cache table, and empty one written under an older CACHE_VERSION."""
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        CREATE TABLE IF NOT EXISTS ohlcv_cache (
            ticker     TEXT NOT NULL,
            period     TEXT NOT NULL,
            date       TEXT NOT NULL,
            open       REAL, high REAL, low REAL, close REAL, volume REAL,
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (ticker, period, date)
        )
    """)
    if con.execute("PRAGMA user_version").fetchone()[0] < CACHE_VERSION:
        con.execute("DELETE FROM ohlcv_cache")
        con.execute(f"PRAGMA user_version = {CACHE_VERSION}")
    con.commit()
    con.close()


def _load_cache(ticker: str, period: str) -> Optional[Tuple[pd.DataFrame, float]]:
    """
    Return (cached OHLCV DataFrame, age in days), or None if not in the database.

    `fetched_at` was always written but never read back, so a cache entry served
    forever regardless of age and an unattended run silently analysed stale prices.
    The freshness decision belongs to the caller — this reports the age, fetch_data
    applies the policy.
    """
    _init_db()
    con = sqlite3.connect(DB_PATH)
    rows = pd.read_sql_query(
        "SELECT date, open, high, low, close, volume, fetched_at FROM ohlcv_cache "
        "WHERE ticker=? AND period=? ORDER BY date",
        con, params=(ticker, period),
    )
    con.close()
    if rows.empty:
        return None

    fetched_at = pd.to_datetime(rows["fetched_at"], errors="coerce").max()
    age_days = (float("inf") if pd.isna(fetched_at)
                else max(0.0, (datetime.now() - fetched_at).total_seconds() / 86400.0))

    rows.index = pd.to_datetime(rows["date"])
    rows = rows.drop(columns=["date", "fetched_at"])
    rows.columns = ["Open", "High", "Low", "Close", "Volume"]
    rows.sort_index(inplace=True)
    return rows, age_days


def _save_cache(ticker: str, period: str, df: pd.DataFrame, current: bool = True) -> None:
    """
    Persist an OHLCV DataFrame into the SQLite cache, replacing the whole
    (ticker, period) snapshot.

    Rows are keyed by date, so INSERT OR REPLACE alone never removed a date that
    had rolled out of a rolling window ("1y" is the last year as of the download
    day). The cache kept growing backwards -- HAPPSTMNDS held 291 "1y" bars back to
    2025-08-07 -- and a cache-served run saw a longer history than a fresh
    download: swing high Rs625.55 (2025-08-21) vs the true 1y Rs526.54, flipping
    fib_levels run to run depending on whether the cache happened to be <1 day old.

    `current=False` stores the rows with no fetch time, which _load_cache reads as
    infinitely old: the next call downloads again, and offline use still has them.
    """
    _init_db()
    con = sqlite3.connect(DB_PATH)
    now = datetime.now().isoformat() if current else ""
    con.execute("DELETE FROM ohlcv_cache WHERE ticker=? AND period=?", (ticker, period))
    con.executemany(
        "INSERT OR REPLACE INTO ohlcv_cache VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (ticker, period, str(idx.date()),
             float(r["Open"]), float(r["High"]),
             float(r["Low"]),  float(r["Close"]), float(r["Volume"]), now)
            for idx, r in df.iterrows()
        ],
    )
    con.commit()
    con.close()


# ══════════════════════════════════════════════════════════════
# 1. DATA FETCHING
# ══════════════════════════════════════════════════════════════
def fetch_data(ticker: str, period: str = "2y", refresh: bool = False,
               max_age_days: Optional[float] = CACHE_MAX_AGE_DAYS) -> pd.DataFrame:
    """
    Download OHLCV data via yfinance, or serve it from the SQLite cache.

    A cache entry older than `max_age_days` is re-downloaded rather than served.
    Pass None to accept the cache at any age (useful offline); pass refresh=True to
    bypass it entirely.

    Prices are as traded: adjusted for splits, not dividends. Levels from this
    history are compared with the actual close, and dividend adjustment lowers every
    bar before an ex-date (INFY 2026-12: AR high Rs1,223.78 vs Rs1,278.90 traded), so
    price looked to be above resistance it had never reached.

    Raises WyckoffDataError rather than exiting, so batch and library callers can
    skip one bad ticker instead of losing the whole run.
    """
    if not refresh:
        cached = _load_cache(ticker, period)
        if cached is not None:
            df_cached, age_days = cached
            if max_age_days is None or age_days <= max_age_days:
                print(f"  ✔ Loaded from cache ({DB_PATH}, "
                      f"{age_days:.1f}d old) — use --refresh to re-download")
                return df_cached
            print("  ⚠ Cache is missing its latest close — re-downloading" if age_days == float("inf")
                  else f"  ⚠ Cache is {age_days:.1f}d old "
                       f"(limit {max_age_days:.1f}d) — re-downloading")
    try:
        raw = yf.download(ticker, period=period, auto_adjust=False, progress=False)
    except Exception as exc:
        raise WyckoffDataError(f"yfinance download failed for '{ticker}': {exc}") from exc

    if raw.empty:
        raise WyckoffDataError(
            f"No data for '{ticker}'. "
            "Use NSE suffix .NS (e.g. RELIANCE.NS) or BSE suffix .BO."
        )

    # Flatten MultiIndex columns produced by recent yfinance versions
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)

    df = raw[["Open", "High", "Low", "Close", "Volume"]].copy()
    df.index = pd.to_datetime(df.index)
    df = df.sort_index().dropna(how="all", subset=["Open", "High", "Low", "Close"])
    df = fill_latest_close(df, ticker)
    complete = df.empty or not pd.isna(df["Close"].iloc[-1])
    if not complete:
        print(f"  ⚠ No close yet for {df.index[-1].date()} — analysis stops one session earlier")
    df = df.dropna()
    _save_cache(ticker, period, df, current=complete)
    return df


# ══════════════════════════════════════════════════════════════
# 2. DERIVED METRICS
# ══════════════════════════════════════════════════════════════
def compute_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """Add volume ratios, candle anatomy, and price-change columns."""
    df = df.copy()
    # .shift(1) excludes the bar being measured from its own baseline. Without it a
    # climax bar inflates its own denominator — the SC on HAPPSTMNDS read 12.3× when
    # the true figure against the preceding 20 bars is 30.8×. The distortion is
    # largest exactly on climax bars, which anchor the entire downstream structure.
    df["vol_avg"]    = df["Volume"].rolling(VOL_WINDOW).mean().shift(1)
    df["vol_ratio"]  = df["Volume"] / df["vol_avg"]
    df["range"]      = df["High"] - df["Low"]
    df["body"]       = (df["Close"] - df["Open"]).abs()
    df["lower_wick"] = np.where(
        df["Close"] >= df["Open"],
        df["Open"]  - df["Low"],
        df["Close"] - df["Low"],
    )
    df["upper_wick"] = np.where(
        df["Close"] >= df["Open"],
        df["High"]  - df["Close"],
        df["High"]  - df["Open"],
    )
    # Shifted for the same reason as vol_avg. Effect here is far smaller — it is a
    # width gate (range >= range_avg * N) rather than a reported figure, and on the
    # HAPPSTMNDS frame the 1.2× gate admits the same 116 bars either way.
    df["range_avg"]  = df["range"].rolling(VOL_WINDOW).mean().shift(1)
    df["is_bull"]    = df["Close"] > df["Open"]
    df["chg_pct"]    = df["Close"].pct_change() * 100
    return df


# ══════════════════════════════════════════════════════════════
# 3. PRIOR DOWNTREND
# ══════════════════════════════════════════════════════════════
def detect_prior_downtrend(df: pd.DataFrame,
                           sc_idx: Optional[int] = None) -> Tuple[bool, float]:
    """
    Return (has_downtrend, peak_to_trough_pct).
    Window ends at sc_idx so markup after the SC does not corrupt
    the measurement.  Falls back to end-of-data if sc_idx is None.
    """
    end = sc_idx if sc_idx is not None else len(df)
    n   = min(DOWNTREND_WINDOW, end)
    sub = df.iloc[max(0, end - n): end]

    peak  = sub["High"].iloc[:n // 2].max()
    trough= sub["Low"].iloc[n // 2:].min()
    decline = (peak - trough) / peak * 100 if peak > 0 else 0

    y = sub["Close"].values
    slope = np.polyfit(np.arange(len(y)), y, 1)[0]

    # A negative slope alone is not enough -- noisy sideways action regularly
    # produces a barely-negative linear-regression slope with nowhere near a real
    # peak-to-trough decline. The slope-only path still requires a smaller, but
    # real, decline (DOWNTREND_SLOPE_MIN_DECLINE) rather than firing on slope sign
    # alone.
    has_downtrend = decline > 15 or (slope < 0 and decline > DOWNTREND_SLOPE_MIN_DECLINE)
    return has_downtrend, decline


# ══════════════════════════════════════════════════════════════
# 4. SWING POINT HELPERS
# ══════════════════════════════════════════════════════════════
def local_lows(series: pd.Series, order: int = SWING_ORDER) -> List[int]:
    result = []
    for i in range(order, len(series) - order):
        win = series.iloc[i - order: i + order + 1]
        if series.iloc[i] <= win.min() + 1e-9:
            result.append(i)
    return result


def local_highs(series: pd.Series, order: int = SWING_ORDER) -> List[int]:
    result = []
    for i in range(order, len(series) - order):
        win = series.iloc[i - order: i + order + 1]
        if series.iloc[i] >= win.max() - 1e-9:
            result.append(i)
    return result


# ══════════════════════════════════════════════════════════════
# 5. PHASE A  —  PS, SC, AR, ST
# ══════════════════════════════════════════════════════════════
def detect_sc(df: pd.DataFrame) -> Optional[Dict]:
    """
    Selling Climax (SC):
    • Volume ≥ 200 % of rolling average
    • Wide range (≥ 1.2× avg range)
    • Long lower wick (≥ 25 % of range)
    • Price near recent lows (lower 35 % of 60-bar range)
    Scans from bar 20 onward; returns the highest-scoring candidate.
    """
    candidates = []
    for i in range(VOL_WINDOW, len(df)):
        row = df.iloc[i]
        if pd.isna(row["vol_ratio"]) or pd.isna(row["range_avg"]):
            continue
        if row["vol_ratio"] < SC_VOL_THRESH:
            continue
        if row["range"] < row["range_avg"] * 1.2:
            continue
        wick_r = row["lower_wick"] / row["range"] if row["range"] > 0 else 0
        # Very high-volume bars are climactic even without a long lower wick
        # (straight crash bars close near lows — still valid SC)
        # vol>=8x: extreme panic dump, waive wick entirely
        # vol>=5x: relax wick to 0.05
        if row["vol_ratio"] >= 8.0:
            wick_threshold = 0.0
        elif row["vol_ratio"] >= 5.0:
            wick_threshold = 0.05
        else:
            wick_threshold = SC_WICK_RATIO
        if wick_r < wick_threshold:
            continue
        # Must be in the lower portion of recent price history
        hi60 = df["High"].iloc[max(0, i - 60): i].max()
        lo60 = df["Low"].iloc[max(0, i - 60): i].min()
        pos  = (row["Low"] - lo60) / (hi60 - lo60 + 1e-9)
        if pos > 0.35:
            continue
        candidates.append({
            "idx":       i,
            "date":      df.index[i],
            "price_low": row["Low"],
            "price_close": row["Close"],
            "volume":    row["Volume"],
            "vol_ratio": row["vol_ratio"],
            "wick_r":    wick_r,
            "score":     row["vol_ratio"] + wick_r,
        })

    if not candidates:
        return None
    # Recency bias: among similar-strength candidates, prefer the most recent SC
    for c in candidates:
        c["score"] *= 1.0 + (c["idx"] / len(df)) * 0.5
    return max(candidates, key=lambda x: x["score"])


def detect_ps(df: pd.DataFrame, sc_idx: int) -> Optional[Dict]:
    """
    Preliminary Support (PS): first significant local low before the SC
    with elevated volume (≥ 100 % of avg), indicating initial buying interest.
    """
    start = max(VOL_WINDOW, sc_idx - 80)
    lows  = local_lows(df["Low"].iloc[start:sc_idx])
    cands = []
    for li in lows:
        i   = li + start
        row = df.iloc[i]
        if pd.isna(row["vol_ratio"]):
            continue
        if row["vol_ratio"] >= PS_VOL_THRESH:
            cands.append({"idx": i, "date": df.index[i],
                          "price_low": row["Low"],
                          "volume": row["Volume"],
                          "vol_ratio": row["vol_ratio"]})
    return cands[-1] if cands else None


def detect_ar(df: pd.DataFrame, sc_idx: int) -> Optional[Dict]:
    """
    Automatic Rally (AR): the sharpest high reached within LOOKBACK_BARS
    after the SC.  Sets the upper boundary of the trading range.
    """
    start = sc_idx + 1
    end   = min(len(df), sc_idx + LOOKBACK_BARS + 1)
    if start >= len(df):
        return None
    sub = df.iloc[start:end]
    if sub.empty:
        return None

    mi   = sub["High"].argmax()
    idx  = start + mi
    high = df["High"].iloc[idx]
    rally_pct = (high - df["Close"].iloc[sc_idx]) / df["Close"].iloc[sc_idx] * 100
    if rally_pct < 3:
        return None

    return {"idx": idx, "date": df.index[idx],
            "price_high": high, "rally_pct": rally_pct}


def detect_sts(df: pd.DataFrame,
               sc_idx: int, ar_idx: int,
               sc_low: float, ar_high: float) -> List[Dict]:
    """
    Secondary Tests (STs): local lows after the AR that:
    • Stay within 10 % of SC low  (testing support)
    • Occur below the midpoint of the trading range
    • Have lower volume than the SC
    """
    sc_vol      = df["Volume"].iloc[sc_idx]
    mid         = (sc_low + ar_high) / 2
    lows        = local_lows(df["Low"].iloc[ar_idx + 1:])
    result      = []
    last_st_idx = -999          # enforce minimum bar gap between STs
    for li in lows:
        i   = li + ar_idx + 1
        if i >= len(df):
            break
        if i - last_st_idx < 5:     # skip STs closer than 5 bars to previous
            continue
        row = df.iloc[i]
        if row["Low"] > mid:
            continue
        if row["Volume"] / sc_vol > ST_MAX_VOL_RATIO:
            continue
        prox = abs(row["Low"] - sc_low) / sc_low
        if prox > 0.10:
            continue
        # CRITICAL: an ST must NOT break below SC low (that would be a Spring)
        if row["Low"] < sc_low * 0.995:
            continue
        result.append({"idx": i, "date": df.index[i],
                       "price_low": row["Low"],
                       "volume": row["Volume"],
                       "vol_ratio_sc": row["Volume"] / sc_vol,
                       "proximity": prox})
        last_st_idx = i
        if len(result) >= 6:
            break
    return result


# ══════════════════════════════════════════════════════════════
# 6. PHASE B  —  cause-building analysis
# ══════════════════════════════════════════════════════════════
def analyze_phase_b(df: pd.DataFrame,
                    sc_idx: int, ar_idx: int,
                    sts: List[Dict]) -> Dict:
    """
    Assess Phase B quality:
    • Volume contraction on down days vs. up days
    • Number of STs (more = stronger cause)
    • Duration of the base
    Returns a quality string and a 0-100 score.
    """
    end   = sts[-1]["idx"] + 1 if sts else len(df)
    sub   = df.iloc[ar_idx: end]
    if sub.empty:
        return {"quality": "Insufficient data", "score": 0,
                "vol_contraction": False,
                "avg_vol_down": 0, "avg_vol_up": 0,
                "num_sts": 0, "duration_bars": 0}

    down = sub[~sub["is_bull"]]
    up   = sub[ sub["is_bull"]]
    avg_dn = down["Volume"].mean() if not down.empty else 0
    avg_up = up  ["Volume"].mean() if not up.empty   else 0
    vol_ok = avg_dn < avg_up if avg_up > 0 else False

    score  = 0
    if vol_ok:
        score += 40
        score += min(len(sub) * 0.4, 30)   # duration only meaningful with vol contraction
    else:
        score += min(len(sub) * 0.1, 10)   # small credit for long base even without contraction
    score += min(len(sts) * 10, 30)

    quality = ("Strong"   if score >= 70
               else "Moderate" if score >= 40
               else "Weak")

    return {"quality": quality, "score": score,
            "vol_contraction": vol_ok,
            "avg_vol_down": avg_dn, "avg_vol_up": avg_up,
            "num_sts": len(sts), "duration_bars": len(sub)}


# ══════════════════════════════════════════════════════════════
# 7. PHASE C  —  Spring
# ══════════════════════════════════════════════════════════════
def detect_spring(df: pd.DataFrame,
                  sc_low: float, ar_high: float,
                  search_from: int) -> Optional[Dict]:
    """
    Spring:
    • Price dips 0–8 % below SC low (the shakeout)
    • Closes back above SC low within SPRING_RECOVER_BARS
    • Ideal: low volume on the break day
    Collects ALL qualifying springs and returns the deepest one
    (lowest price_low) to handle double-bottom shakeout patterns.
    """
    candidates = []
    for i in range(search_from, len(df) - SPRING_RECOVER_BARS):
        row   = df.iloc[i]
        low   = row["Low"]
        break_pct = (sc_low - low) / sc_low * 100
        if break_pct <= 0 or break_pct > SPRING_MAX_BREAK * 100:
            continue
        # Quick recovery check
        window     = df.iloc[i: i + SPRING_RECOVER_BARS + 1]
        max_close  = window["Close"].max()
        if max_close <= sc_low:
            continue
        vol_ratio  = row["vol_ratio"] if not pd.isna(row["vol_ratio"]) else 1.0
        rec_local  = window["Close"].values.argmax()
        candidates.append({
            "idx":          i,
            "date":         df.index[i],
            "price_low":    low,
            "break_pct":    break_pct,
            "volume":       row["Volume"],
            "vol_ratio":    vol_ratio,
            "recovery_bars": int(rec_local),
            "spring_type":  ("Low-vol (ideal)" if vol_ratio < 1.0
                             else "High-vol (less ideal)"),
        })
    # Return the deepest shakeout; handles double-bottom scenarios correctly
    return min(candidates, key=lambda x: x["price_low"]) if candidates else None


# ══════════════════════════════════════════════════════════════
# 8. PHASE D  —  SOS, LPS, BUEC
# ══════════════════════════════════════════════════════════════
def detect_sos(df: pd.DataFrame,
               ar_high: float,
               search_from: int) -> Optional[Dict]:
    """
    Sign of Strength (SOS):
    • Bullish close above AR high
    • Volume ≥ 150 % of average
    • Wide candle range (≥ 1.2× avg range)
    • Next SOS_CONFIRM_BARS bars exist and do NOT close back inside the range

    A breakout too recent to have those bars is not reported yet: 9 of 53 such
    breakouts vanished within 5 bars on the 92-stock replay (task:080aada9).
    """
    for i in range(search_from, len(df) - SOS_CONFIRM_BARS):
        row = df.iloc[i]
        if not row["is_bull"]:
            continue
        if row["Close"] <= ar_high:
            continue
        if pd.isna(row["vol_ratio"]) or row["vol_ratio"] < SOS_VOL_THRESH:
            continue
        if (not pd.isna(row["range_avg"])
                and row["range"] < row["range_avg"] * SOS_RANGE_MULT):
            continue
        # Sustained break — the confirming bars must stay above ar_high
        future = df.iloc[i + 1: i + 1 + SOS_CONFIRM_BARS]
        if (future["Close"] < ar_high).any():
            continue
        return {
            "idx":          i,
            "date":         df.index[i],
            "price_close":  row["Close"],
            "price_high":   row["High"],
            "volume":       row["Volume"],
            "vol_ratio":    row["vol_ratio"],
            "breakout_pct": (row["Close"] - ar_high) / ar_high * 100,
        }
    return None


def breakout_failed(df: pd.DataFrame, ar_high: float) -> bool:
    """
    True when the latest close is back inside the range after an SOS.

    A pullback to within RANGE_TOLERANCE of the AR high is a normal back-up
    (LPS / BUEC use the same band), so only a close below that band counts.
    """
    return float(df["Close"].iloc[-1]) < ar_high * (1 - RANGE_TOLERANCE)


def detect_lps(df: pd.DataFrame,
               sos_idx: int,
               ar_high: float) -> List[Dict]:
    """
    Last Points of Support (LPS):
    • Higher lows after the SOS that hold above AR high (former resistance)
    • Pullbacks ideally on below-average volume
    """
    lows   = local_lows(df["Low"].iloc[sos_idx + 1:], order=3)
    result = []
    prev   = df["Low"].iloc[sos_idx]
    for li in lows:
        i   = li + sos_idx + 1
        if i >= len(df):
            break
        row = df.iloc[i]
        if row["Low"] < ar_high * (1 - RANGE_TOLERANCE):
            continue
        if row["Low"] <= prev:
            continue
        result.append({"idx": i, "date": df.index[i],
                       "price_low": row["Low"],
                       "volume":    row["Volume"],
                       "vol_ratio": row["vol_ratio"] if not pd.isna(row["vol_ratio"]) else 1})
        prev = row["Low"]
        if len(result) >= 3:
            break
    return result


def detect_buec(df: pd.DataFrame,
                sos_idx: int,
                ar_high: float) -> Optional[Dict]:
    """
    Back-Up to Edge of Creek (BUEC):
    • Low-volume pullback (< 80 % of SOS volume) after SOS
    • Price tests former AR-high as new support (within 3 %)
    • Does not re-enter the old accumulation range
    """
    sos_vol = df["Volume"].iloc[sos_idx]
    end     = min(len(df), sos_idx + 20)
    for i in range(sos_idx + 1, end):
        row = df.iloc[i]
        if row["Low"] < ar_high * (1 - RANGE_TOLERANCE):
            continue
        prox = abs(row["Low"] - ar_high) / ar_high
        if prox > RANGE_TOLERANCE:
            continue
        if row["Volume"] / sos_vol > 0.80:
            continue
        return {"idx": i, "date": df.index[i],
                "price_low": row["Low"],
                "volume":    row["Volume"],
                "vol_sos_r": row["Volume"] / sos_vol}
    return None


# ══════════════════════════════════════════════════════════════
# 9. WYCKOFF DISTRIBUTION DETECTION
# ══════════════════════════════════════════════════════════════
def detect_prior_uptrend(df: pd.DataFrame,
                         bc_idx: Optional[int] = None) -> Tuple[bool, float]:
    """
    Check if there is a significant prior uptrend before a potential distribution zone.
    Returns (trending_up: bool, rise_pct: float).
    """
    end   = bc_idx if bc_idx is not None else len(df)
    start = max(0, end - UPTREND_WINDOW)
    seg   = df.iloc[start:end]
    if len(seg) < 10:
        return False, 0.0
    lo      = seg["Low"].min()
    hi      = seg["High"].max()
    rise    = (hi - lo) / lo * 100 if lo > 0 else 0.0
    lo_pos  = int(seg["Low"].argmin())
    hi_pos  = int(seg["High"].argmax())
    return (hi_pos > lo_pos and rise >= 10.0), rise


def detect_bc(df: pd.DataFrame) -> Optional[Dict]:
    """
    Buying Climax (BC):
    • High volume (≥ BC_VOL_THRESH × avg)
    • Wide range (≥ 1.5× avg range)
    • Bar is in the upper 20 % of the 60-bar range
    • Upper wick ≥ 15 % of range OR body closes in the lower half of the bar
      (professional selling into retail buying)
    Scores candidates by (vol_ratio + upper_wick_ratio) × recency and picks the best.
    """
    candidates = []
    for i in range(VOL_WINDOW + 60, len(df)):
        row = df.iloc[i]
        if row["vol_ratio"] < BC_VOL_THRESH:
            continue
        if row["range"] < row["range_avg"] * 1.5:
            continue
        upper_wick   = row["High"] - max(row["Open"], row["Close"])
        upper_wick_r = upper_wick / row["range"] if row["range"] > 0 else 0
        body_pos     = ((min(row["Open"], row["Close"]) - row["Low"])
                        / row["range"]) if row["range"] > 0 else 0.5
        # Must show rejection OR close in lower half of bar
        if upper_wick_r < 0.15 and body_pos > 0.5:
            continue
        # Must be near the 60-bar high (top 20 %)
        hi60 = df["High"].iloc[max(0, i - 60):i].max()
        lo60 = df["Low"].iloc[max(0, i - 60):i].min()
        pos  = (row["High"] - lo60) / (hi60 - lo60 + 1e-9)
        if pos < 0.80:
            continue
        recency = 1 + (i / len(df)) * 0.5
        candidates.append({
            "idx":          i,
            "date":         df.index[i],
            "price_high":   row["High"],
            "price_close":  row["Close"],
            "volume":       row["Volume"],
            "vol_ratio":    row["vol_ratio"],
            "upper_wick_r": upper_wick_r,
            "score":        (row["vol_ratio"] + upper_wick_r) * recency,
        })
    if not candidates:
        return None
    return max(candidates, key=lambda x: x["score"])


def detect_dist_ar(df: pd.DataFrame, bc_idx: int) -> Optional[Dict]:
    """
    Automatic Reaction (AR) after BC:
    The first significant low within 30 bars of the BC — sets the support level (ice).
    """
    end = min(len(df), bc_idx + 30)
    sub = df.iloc[bc_idx + 1:end]
    if sub.empty:
        return None
    min_date = sub["Low"].idxmin()
    i        = df.index.get_loc(min_date)
    row      = df.iloc[i]
    bc_high  = df.iloc[bc_idx]["High"]
    return {
        "idx":       i,
        "date":      df.index[i],
        "price_low": row["Low"],
        "volume":    row["Volume"],
        "vol_ratio": row["vol_ratio"],
        "drop_pct":  (bc_high - row["Low"]) / bc_high * 100,
    }


def detect_uts(df: pd.DataFrame,
               bc_idx: int,
               bc_high: float) -> List[Dict]:
    """
    Upthrusts / Secondary Tests (UTs) after BC:
    Weak rallies that approach or exceed BC high on lower-than-BC volume
    before reversing — confirming supply still overhangs the market.
    """
    bc_vol  = df.iloc[bc_idx]["Volume"]
    results = []
    i       = bc_idx + 5
    end     = min(len(df), bc_idx + DIST_SEARCH_BARS)
    while i < end:
        row = df.iloc[i]
        near_bc  = row["High"] >= bc_high * 0.95
        low_vol  = row["Volume"] < bc_vol * 0.75
        if near_bc and low_vol:
            upper_wick = row["High"] - max(row["Open"], row["Close"])
            results.append({
                "idx":          i,
                "date":         df.index[i],
                "price_high":   row["High"],
                "volume":       row["Volume"],
                "vol_bc_r":     row["Volume"] / bc_vol,
                "upper_wick_r": upper_wick / row["range"] if row["range"] > 0 else 0,
                "is_upthrust":  row["High"] > bc_high,
            })
            i += 5  # skip ahead to avoid clustering
        else:
            i += 1
    return results[:5]


def detect_utad(df: pd.DataFrame,
                bc_idx: int,
                bc_high: float) -> Optional[Dict]:
    """
    Upthrust After Distribution (UTAD):
    A new price high above BC that closes back below BC high — the final bull trap.
    Marks Phase C of distribution. Low volume confirms absence of genuine demand.

    Shares DIST_SEARCH_BARS with detect_uts — the two describe the same distribution
    window and previously disagreed, with UTs stopping at bc_idx+200 while UTADs were
    searched to the end of the frame.
    """
    candidates = []
    end = min(len(df), bc_idx + DIST_SEARCH_BARS)
    for i in range(bc_idx + 20, end):
        row = df.iloc[i]
        if row["High"] <= bc_high:
            continue
        if row["Close"] >= bc_high:   # must close back below
            continue
        # The docstring's low-volume requirement was never enforced. Without it a
        # genuine high-volume breakout that merely closed soft reads as a bull trap.
        if not pd.isna(row["vol_ratio"]) and row["vol_ratio"] > UTAD_MAX_VOL_RATIO:
            continue
        upper_wick   = row["High"] - max(row["Open"], row["Close"])
        upper_wick_r = upper_wick / row["range"] if row["range"] > 0 else 0
        candidates.append({
            "idx":          i,
            "date":         df.index[i],
            "price_high":   row["High"],
            "price_close":  row["Close"],
            "volume":       row["Volume"],
            "vol_ratio":    row["vol_ratio"],
            "upper_wick_r": upper_wick_r,
            "new_high_pct": (row["High"] - bc_high) / bc_high * 100,
        })
    if not candidates:
        return None
    return candidates[-1]   # most recent UTAD


def detect_sow(df: pd.DataFrame,
               bc_idx: int,
               ar_low: float) -> Optional[Dict]:
    """
    Sign of Weakness (SOW):
    A close below the AR low (the 'ice') on above-average volume and a wide
    bearish range bar — confirms distribution and begins Phase D.
    """
    candidates = []
    for i in range(bc_idx + 5, len(df)):
        row = df.iloc[i]
        if row["Close"] >= ar_low:
            continue
        if row["vol_ratio"] < SOW_VOL_THRESH:
            continue
        if row["range"] < row["range_avg"]:
            continue
        if row["is_bull"]:
            continue
        breakdown_pct = (ar_low - row["Close"]) / ar_low * 100
        candidates.append({
            "idx":           i,
            "date":          df.index[i],
            "price_close":   row["Close"],
            "volume":        row["Volume"],
            "vol_ratio":     row["vol_ratio"],
            "breakdown_pct": breakdown_pct,
            "score":         row["vol_ratio"] * breakdown_pct * (i / len(df)),
        })
    if not candidates:
        return None
    return max(candidates, key=lambda x: x["score"])


def detect_lpsy(df: pd.DataFrame,
                sow_idx: int,
                ar_low: float) -> Optional[Dict]:
    """
    Last Point of Supply (LPSY):
    A low-volume rally after SOW that stalls at or below the old AR low
    (now resistance). Confirms distribution is complete and markdown imminent.
    """
    end        = min(len(df), sow_idx + 40)
    sow_close  = df.iloc[sow_idx]["Close"]
    candidates = []
    for i in range(sow_idx + 1, end):
        row = df.iloc[i]
        if row["High"] > ar_low * 1.03:  # must not convincingly reclaim ice
            continue
        if row["High"] < sow_close * 1.01:  # must at least bounce
            continue
        if row["vol_ratio"] > 1.0:          # dry up of demand
            continue
        candidates.append({
            "idx":           i,
            "date":          df.index[i],
            "price_high":    row["High"],
            "price_close":   row["Close"],
            "volume":        row["Volume"],
            "vol_ratio":     row["vol_ratio"],
            "dist_from_ice": (ar_low - row["High"]) / ar_low * 100,
        })
    if not candidates:
        return None
    return max(candidates, key=lambda x: x["price_high"])


# ══════════════════════════════════════════════════════════════
# 10. PHASE CLASSIFICATION
# ══════════════════════════════════════════════════════════════
def classify_phase(events: Dict,
                   df: Optional[pd.DataFrame] = None) -> Tuple[str, str, int]:
    """
    Determine the current Wyckoff phase letter, description, and
    a rough confidence percentage based on detected events.
    """
    sc     = events.get("sc")
    ar     = events.get("ar")
    sts    = events.get("sts", [])
    spring = events.get("spring")
    sos    = events.get("sos")
    lps    = events.get("lps", [])
    buec   = events.get("buec")

    # Price is currently below the SC low. That is either a spring in progress or a
    # genuine structure violation, and the two are the same event distinguished only
    # by what happens next — so they must share one threshold rather than being
    # decided by different code paths. A break stays "possible spring" while it is
    # both shallow enough (SPRING_MAX_BREAK) and recent enough (SPRING_RECOVER_BARS)
    # to still qualify as one; past either bound the structure is broken.
    #
    # Note the deliberate difference in price basis: detect_spring tests each bar's
    # LOW (did a shakeout pierce support?), while this tests the latest CLOSE (is the
    # structure broken right now?). An intraday wick below support that closes back
    # above is a spring, not a violation.
    if sc and df is not None:
        sc_low       = sc["price_low"]
        latest_close = float(df["Close"].iloc[-1])
        if latest_close < sc_low:
            drop_pct = (sc_low - latest_close) / sc_low * 100
            closes   = df["Close"].values
            bars_below = 0
            for c in closes[::-1]:
                if c < sc_low:
                    bars_below += 1
                else:
                    break
            within_depth = drop_pct <= SPRING_MAX_BREAK * 100
            within_time  = bars_below <= SPRING_RECOVER_BARS
            if within_depth and within_time:
                return ("C?",
                        f"Phase C? — Possible Spring in progress "
                        f"({drop_pct:.1f}% below SC low, {bars_below} bar(s) unrecovered)",
                        40)
            return ("!", f"Structure Violated — Price {drop_pct:.1f}% below SC low ({sc_low:.2f})", 0)

    # Phase E: all last 10 bars above AR high with sustained bullish volume
    if sos and df is not None and ar is not None:
        ar_high  = ar["price_high"]
        tail     = df.tail(10)
        above_ar = bool((tail["Close"] > ar_high).all())
        bull_vol = int(((tail["is_bull"]) & (tail["vol_ratio"].fillna(0) > 1.0)).sum()) >= 3
        if above_ar and bull_vol:
            return ("E", "Phase E — Confirmed Markup / Uptrend", 95)

    if sos:
        conf = 70 + (10 if lps else 0) + (10 if buec else 0)
        return ("D", "Phase D — Sign of Strength / Markup Transition", min(conf, 90))
    failed = events.get("failed_sos")
    note = f" (breakout of {_d(failed['date'])} failed)" if failed else ""
    if spring:
        return ("C", f"Phase C — Spring / Shakeout Detected{note}", 75)
    if sc and ar:
        if len(sts) >= 2:
            return ("B", f"Phase B — Building the Cause (Multiple STs){note}", 70)
        if len(sts) == 1:
            return ("B", f"Phase B — Building the Cause (Early){note}", 55)
        return ("A", f"Phase A — Stopping the Downtrend (AR confirmed){note}", 65)
    if sc:
        return ("A", "Phase A — Selling Climax detected, awaiting AR", 50)
    return ("?", "No clear Wyckoff Accumulation pattern detected", 15)


# ══════════════════════════════════════════════════════════════
# 10. ACCUMULATION SCORE
# ══════════════════════════════════════════════════════════════
def accumulation_score(events: Dict,
                       phase_b: Dict,
                       has_downtrend: bool,
                       phase_letter: Optional[str] = None) -> Dict:
    """
    Composite 0-100 score based on confirmed Wyckoff events.

    `phase_letter` is classify_phase()'s current-state letter for the same
    events. When it is "!" (Structure Violated -- price closed below the SC
    low, past the spring-recovery window), the historical event tally is
    still itemized in `breakdown` for reference, but `total` is zeroed and
    `label` overridden: a violated structure's historical quality no longer
    describes its current validity, and a nonzero score here previously let
    a report show e.g. "Accumulation Score: 90/100 -- Strong accumulation"
    directly beside a "STRUCTURE VIOLATED" banner from the same events. This
    mirrors classify_phase's own confidence=0 for the "!" state.
    """
    score = 0
    breakdown = {}

    def add(label, pts):
        nonlocal score
        score += pts
        breakdown[label] = pts

    if has_downtrend:
        add("Prior downtrend",   10)
    if events.get("sc"):
        add("Selling Climax",    min(int(events["sc"]["vol_ratio"] * 5), 15))
    if events.get("ar"):
        add("Automatic Rally",   10)
    n_sts = len(events.get("sts", []))
    if n_sts:
        add("Secondary Tests",   min(n_sts * 5, 15))
    if phase_b.get("vol_contraction"):
        add("Volume contraction (Phase B)", 10)
    if events.get("spring"):
        add("Spring detected",   15)
    if events.get("sos"):
        add("Sign of Strength",  15)
    if events.get("lps"):
        add("LPS",               5)
    if events.get("buec"):
        add("BUEC",              5)

    score = min(score, 100)
    if phase_letter == "!":
        breakdown["Structure Violated (score zeroed)"] = -score
        score = 0
        label = "Structure Violated -- historical score no longer valid"
    else:
        label = ("Strong accumulation"   if score >= 75
                 else "Moderate accumulation" if score >= 50
                 else "Weak / No accumulation")
    return {"total": score, "breakdown": breakdown, "label": label}


# ══════════════════════════════════════════════════════════════
# 11. DISTRIBUTION PHASE CLASSIFICATION + SCORE
# ══════════════════════════════════════════════════════════════
def classify_dist_phase(dist_events: Dict,
                        df: Optional[pd.DataFrame] = None) -> Tuple[str, str, int]:
    """
    Determine the current Wyckoff Distribution phase and confidence.
    Returns (phase_letter, description, confidence_pct).

    With `df`, the latest close is checked against the BC high and the phase is
    "!" (Distribution Invalidated) once price has broken out above it. Before any
    SOW a close above the BC high may still be an upthrust, so it gets the same
    depth and time allowance a spring gets below the SC low. After a SOW the read
    is a markdown, which a close above the BC high contradicts outright.
    """
    bc   = dist_events.get("bc")
    ar   = dist_events.get("ar")
    uts  = dist_events.get("uts", [])
    utad = dist_events.get("utad")
    sow  = dist_events.get("sow")
    lpsy = dist_events.get("lpsy")

    if not bc:
        return ("?", "No distribution pattern detected", 10)

    if df is not None:
        bc_high = bc["price_high"]
        closes  = df["Close"].to_numpy(dtype=float)
        if closes[-1] > bc_high:
            rise_pct = (closes[-1] - bc_high) / bc_high * 100
            inside   = np.flatnonzero(closes <= bc_high)
            bars_above = len(closes) - 1 - (inside[-1] if len(inside) else -1)
            if (sow or rise_pct > SPRING_MAX_BREAK * 100
                    or bars_above > SPRING_RECOVER_BARS):
                return ("!", f"Distribution Invalidated — Price {rise_pct:.1f}% "
                             f"above BC high ({bc_high:.2f})", 0)

    if sow and lpsy:
        return ("E", "Phase E — Confirmed Markdown / Downtrend", 90)
    if sow:
        return ("D", "Phase D — Sign of Weakness / Distribution Confirmed", 80)
    if utad:
        return ("C", "Phase C — UTAD Bull Trap Detected", 70)
    if ar and len(uts) >= 2:
        return ("B", "Phase B — Distribution Buildup (Multiple UTs)", 65)
    if ar and len(uts) >= 1:
        return ("B", "Phase B — Distribution Buildup (Early)", 50)
    if ar:
        return ("A", "Phase A — Buying Climax + AR Confirmed", 55)
    return ("A", "Phase A — Buying Climax Only (AR pending)", 40)


def distribution_score(dist_events: Dict, has_uptrend: bool,
                       phase_letter: Optional[str] = None) -> Dict:
    """
    Composite 0-100 distribution risk score based on confirmed distribution events.

    `phase_letter` is classify_dist_phase()'s letter for the same events; "!"
    zeroes the total, as accumulation_score() does for a violated structure.
    """
    score     = 0
    breakdown = {}

    def add(label, pts):
        nonlocal score
        score += pts
        breakdown[label] = pts

    if has_uptrend:
        add("Prior uptrend", 10)
    bc = dist_events.get("bc")
    if bc:
        add("Buying Climax", min(int(bc["vol_ratio"] * 5), 15))
    if dist_events.get("ar"):
        add("Automatic Reaction (AR)", 10)
    n_uts = len(dist_events.get("uts", []))
    if n_uts:
        add("Upthrusts / Secondary Tests", min(n_uts * 5, 15))
    if dist_events.get("utad"):
        add("UTAD (Bull Trap)", 15)
    if dist_events.get("sow"):
        add("Sign of Weakness (SOW)", 20)
    if dist_events.get("lpsy"):
        add("Last Point of Supply (LPSY)", 10)

    score = min(score, 100)
    if phase_letter == "!":
        breakdown["Distribution Invalidated (score zeroed)"] = -score
        score = 0
        label = "Distribution Invalidated -- historical score no longer valid"
    else:
        label = ("High distribution risk"     if score >= 60
                 else "Moderate distribution risk" if score >= 35
                 else "Low distribution risk")
    return {"total": score, "breakdown": breakdown, "label": label}


# ══════════════════════════════════════════════════════════════
# 12. HTML REPORT
# ══════════════════════════════════════════════════════════════
def _d(d) -> str:
    """Format a date value."""
    try:
        return pd.Timestamp(d).strftime("%d %b %Y")
    except Exception:
        return "N/A"


def _p(p) -> str:
    """Format a price in INR."""
    return f"₹{p:,.2f}" if p is not None else "N/A"


def generate_html(ticker: str, df: pd.DataFrame, events: Dict,
                  phase_info: Tuple, score_info: Dict,
                  phase_b: Dict,
                  has_downtrend: bool, decline_pct: float,
                  dist_events: Optional[Dict] = None,
                  dist_phase_info: Optional[Tuple] = None,
                  dist_score_info: Optional[Dict] = None) -> str:

    phase_letter, phase_desc, confidence = phase_info
    sc     = events.get("sc")
    ps     = events.get("ps")
    ar     = events.get("ar")
    sts    = events.get("sts", [])
    spring = events.get("spring")
    sos    = events.get("sos")
    lps    = events.get("lps", [])
    buec   = events.get("buec")

    latest_close = float(df["Close"].iloc[-1])
    latest_date  = df.index[-1]
    tr_low  = sc["price_low"]   if sc else None
    tr_high = ar["price_high"]  if ar else None
    score   = score_info["total"]

    PHASE_COLORS = {"A": "#FF6B6B", "B": "#FFA500",
                    "C": "#FFD700", "D": "#90EE90",
                    "E": "#00C851", "?": "#888", "!": "#FF0033"}
    pcolor  = PHASE_COLORS.get(phase_letter, "#888")
    scolor  = "#00C851" if score >= 75 else "#FFA500" if score >= 50 else "#FF6B6B"

    # ── Event rows ────────────────────────────────────────────
    rows = ""

    def row(badge, cls, name, phase, event_d, price, vol_label, notes):
        return (
            f'<tr class="ev-{cls}">'
            f'<td><span class="badge b-{cls}">{badge}</span></td>'
            f"<td>{name}</td><td>{phase}</td>"
            f"<td>{event_d}</td><td>{price}</td>"
            f"<td>{vol_label}</td><td>{notes}</td></tr>"
        )

    if ps:
        rows += row("PS", "ps", "Preliminary Support", "A",
                    _d(ps["date"]), _p(ps["price_low"]),
                    f"{ps['vol_ratio']:.1f}× avg",
                    "First buying interest slowing the decline.")
    if sc:
        rows += row("SC", "sc", "Selling Climax", "A",
                    _d(sc["date"]), _p(sc["price_low"]),
                    f"{sc['vol_ratio']:.1f}× avg",
                    f"Panic selling absorbed by institutions. "
                    f"Support set at {_p(sc['price_low'])}.")
    if ar:
        rows += row("AR", "ar", "Automatic Rally", "A",
                    _d(ar["date"]), _p(ar["price_high"]),
                    "—",
                    f"Resistance ceiling {_p(ar['price_high'])}. "
                    f"Rally of {ar['rally_pct']:.1f}%.")
    for j, st in enumerate(sts, 1):
        rows += row(f"ST{j}", "st", f"Secondary Test #{j}", "A/B",
                    _d(st["date"]), _p(st["price_low"]),
                    f"{st['vol_ratio_sc']:.1f}× SC vol",
                    f"Supply diminishing. Vol = {st['vol_ratio_sc']*100:.0f}% of SC.")
    if spring:
        rows += row("SPR", "spring", "Spring", "C",
                    _d(spring["date"]), _p(spring["price_low"]),
                    f"{spring['vol_ratio']:.1f}× avg",
                    f"Broke SC low by {spring['break_pct']:.1f}%. "
                    f"Recovered in {spring['recovery_bars']} bar(s). "
                    f"{spring['spring_type']}.")
    if sos:
        rows += row("SOS", "sos", "Sign of Strength", "D",
                    _d(sos["date"]), _p(sos["price_close"]),
                    f"{sos['vol_ratio']:.1f}× avg",
                    f"Breakout above AR high by {sos['breakout_pct']:.1f}%. "
                    f"Strong demand dominance.")
    for j, lp in enumerate(lps, 1):
        rows += row(f"LPS{j}", "lps", f"Last Point of Support #{j}", "D",
                    _d(lp["date"]), _p(lp["price_low"]),
                    f"{lp['vol_ratio']:.1f}× avg",
                    "Higher low on low volume. Good add-on entry.")
    if buec:
        rows += row("BUEC", "buec", "Back-Up to Edge of Creek", "D",
                    _d(buec["date"]), _p(buec["price_low"]),
                    f"{buec['vol_sos_r']:.1f}× SOS vol",
                    "Low-vol pullback to former resistance (now support).")

    # ── Score breakdown rows ──────────────────────────────────
    score_rows = "".join(
        f"<tr><td>{k}</td>"
        f"<td style='text-align:right'><strong>{v:+d}</strong></td></tr>"
        for k, v in score_info["breakdown"].items()
    )

    # ── Recent volume (last 5 bars) ───────────────────────────
    vol5 = ""
    for idx, r in df.tail(5).iterrows():
        c = "#00C851" if r["is_bull"] else "#FF6B6B"
        arr = "▲" if r["is_bull"] else "▼"
        vr  = f"{r['vol_ratio']:.2f}×" if not pd.isna(r["vol_ratio"]) else "—"
        vol5 += (
            f"<tr><td>{_d(idx)}</td>"
            f"<td style='color:{c}'>{_p(float(r['Close']))}</td>"
            f"<td style='color:{c}'>{arr} {abs(r['chg_pct']):.2f}%</td>"
            f"<td>{int(r['Volume']):,}</td><td>{vr}</td></tr>"
        )

    # ── Checklist ─────────────────────────────────────────────
    def chk(cond, label):
        ic = "✔" if cond else "✖"
        cl = "check" if cond else "cross"
        return f"<li><span class='{cl}'>{ic}</span> {label}</li>"

    checklist = "".join([
        chk(has_downtrend, f"Prior downtrend ({decline_pct:.1f}% decline)"),
        chk(bool(sc),    f"Selling Climax — {_d(sc['date']) if sc else 'Not found'}"),
        chk(bool(ar),    f"Automatic Rally — {_d(ar['date']) if ar else 'Not found'}"),
        chk(len(sts) >= 1, f"Secondary Tests — {len(sts)} detected"),
        chk(phase_b.get("vol_contraction", False),
            "Volume contraction on down moves (Phase B)"),
        chk(bool(spring), f"Spring — {_d(spring['date']) if spring else 'Not yet detected'}"),
        chk(bool(sos),    "Sign of Strength — " + (
            _d(sos["date"]) if sos
            else f"{_d(events['failed_sos']['date'])} breakout failed" if events.get("failed_sos")
            else "Not yet detected")),
        chk(bool(lps),    f"Last Points of Support — {len(lps)} detected"),
        chk(bool(buec),   f"BUEC — {_d(buec['date']) if buec else 'Not yet detected'}"),
    ])

    # ── Trading range block ───────────────────────────────────
    if tr_low and tr_high:
        rng_w = tr_high - tr_low
        rng_p = rng_w / tr_low * 100
        pos   = (latest_close - tr_low) / (tr_high - tr_low) * 100 if tr_high != tr_low else 0
        pos_lbl = ("ABOVE range ✅" if latest_close > tr_high
                   else "BELOW range ⚠️" if latest_close < tr_low
                   else "Within range")
        tr_block = f"""
        <div class="section">
          <h2>📐 Trading Range</h2>
          <div class="grid2">
            <div class="kv"><label>Support (SC Low)</label>
              <span style="color:#FF6B6B">{_p(tr_low)}</span></div>
            <div class="kv"><label>Resistance (AR High)</label>
              <span style="color:#00C851">{_p(tr_high)}</span></div>
            <div class="kv"><label>Range Width (₹ / %)</label>
              <span>{_p(rng_w)} / {rng_p:.1f}%</span></div>
            <div class="kv"><label>Current price position</label>
              <span>{pos:.0f}% of range</span></div>
            <div class="kv"><label>Latest close vs AR High</label>
              <span>{pos_lbl}</span></div>
          </div>
        </div>"""
    else:
        tr_block = ""

    # ── Phase B block ─────────────────────────────────────────
    pb_block = ""
    if sc and ar:
        vc = "✅ Yes" if phase_b.get("vol_contraction") else "❌ No"
        pb_block = f"""
        <div class="section">
          <h2>🔄 Phase B — Cause Building</h2>
          <table>
            <tr><td>Quality</td><td><strong>{phase_b.get('quality','N/A')}</strong></td></tr>
            <tr><td>Volume contraction on down days</td><td>{vc}</td></tr>
            <tr><td>Avg volume on down days</td>
                <td>{phase_b.get('avg_vol_down',0):,.0f}</td></tr>
            <tr><td>Avg volume on up days</td>
                <td>{phase_b.get('avg_vol_up',0):,.0f}</td></tr>
            <tr><td>Secondary Tests</td><td>{phase_b.get('num_sts',0)}</td></tr>
            <tr><td>Phase B duration (bars)</td>
                <td>{phase_b.get('duration_bars',0)}</td></tr>
            <tr><td>Phase B score</td>
                <td><strong>{phase_b.get('score',0):.0f}/100</strong></td></tr>
          </table>
        </div>"""

    # ── Event timeline block (avoid nested f-string limitation) ──
    if not rows:
        event_block = "<p style='color:#8b949e'>No events detected — try a longer period or different ticker.</p>"
    else:
        event_block = (
            "<table>"
            "<thead><tr>"
            "<th>Event</th><th>Name</th><th>Phase</th>"
            "<th>Date</th><th>Price</th><th>Volume</th><th>Notes</th>"
            "</tr></thead>"
            f"<tbody>{rows}</tbody>"
            "</table>"
        )

    # ── Distribution risk section ─────────────────────────────
    dist_section = ""
    dist_events  = dist_events or {}
    if dist_events.get("bc"):
        dbc   = dist_events.get("bc")
        dar   = dist_events.get("ar")
        d_uts = dist_events.get("uts", [])
        dutad = dist_events.get("utad")
        dsow  = dist_events.get("sow")
        dlpsy = dist_events.get("lpsy")
        dph_letter, dph_desc, dph_conf = dist_phase_info or ("?", "Unknown", 0)
        ds       = dist_score_info or {}
        d_score  = ds.get("total", 0)
        d_label  = ds.get("label", "")
        d_scolor = "#FF3333" if d_score >= 60 else "#FFA500" if d_score >= 35 else "#888"

        d_rows = ""
        if dbc:
            d_rows += row("BC", "bc", "Buying Climax", "A",
                          _d(dbc["date"]), _p(dbc["price_high"]),
                          f"{dbc['vol_ratio']:.1f}× avg",
                          "Exhaustion buying on climactic volume. Supply absorbing retail demand.")
        if dar:
            d_rows += row("AR", "dar", "Automatic Reaction", "A",
                          _d(dar["date"]), _p(dar["price_low"]),
                          f"{dar['vol_ratio']:.1f}× avg",
                          f"Sharp drop after BC sets the ice (support) at {_p(dar['price_low'])}.")
        for j, ut in enumerate(d_uts, 1):
            ut_lbl = "Upthrust (above BC)" if ut.get("is_upthrust") else f"Secondary Test #{j}"
            d_rows += row(f"UT{j}", "ut", ut_lbl, "B",
                          _d(ut["date"]), _p(ut["price_high"]),
                          f"{ut['vol_bc_r']:.1f}× BC vol",
                          "Weak rally on declining volume. Supply still overhanging.")
        if dutad:
            d_rows += row("UTAD", "utad", "Upthrust After Distribution", "C",
                          _d(dutad["date"]), _p(dutad["price_high"]),
                          f"{dutad['vol_ratio']:.1f}× avg",
                          f"Bull trap: new high +{dutad['new_high_pct']:.1f}% above BC, "
                          f"closed back below. Final shakeout.")
        if dsow:
            d_rows += row("SOW", "sow", "Sign of Weakness", "D",
                          _d(dsow["date"]), _p(dsow["price_close"]),
                          f"{dsow['vol_ratio']:.1f}× avg",
                          f"Broke through ice by {dsow['breakdown_pct']:.1f}%. "
                          f"High-volume breakdown confirms distribution.")
        if dlpsy:
            d_rows += row("LPSY", "lpsy", "Last Point of Supply", "D/E",
                          _d(dlpsy["date"]), _p(dlpsy["price_high"]),
                          f"{dlpsy['vol_ratio']:.1f}× avg",
                          "Weak rally unable to reach old support. "
                          "Distribution complete, markdown imminent.")

        d_score_rows = "".join(
            f"<tr><td>{k}</td>"
            f"<td style='text-align:right'><strong>{v:+d}</strong></td></tr>"
            for k, v in ds.get("breakdown", {}).items()
        )
        d_event_block = (
            "<table><thead><tr>"
            "<th>Event</th><th>Name</th><th>Phase</th>"
            "<th>Date</th><th>Price</th><th>Volume</th><th>Notes</th>"
            "</tr></thead>"
            f"<tbody>{d_rows}</tbody></table>"
        ) if d_rows else "<p style='color:#8b949e'>No distribution events detected.</p>"

        dist_section = f"""
        <div class="section" style="border-color:#5a1a1a">
          <h2 style="color:#FF6B6B">⚠️ Distribution Risk Analysis</h2>
          <div class="cards" style="margin-bottom:14px">
            <div class="card" style="border-color:#5a1a1a">
              <div class="card-lbl">Distribution Phase</div>
              <div class="circle" style="background:#c0392b;font-size:1.5rem;color:#fff">{dph_letter}</div>
              <div class="card-val" style="font-size:.9rem;color:#FF6B6B">{dph_desc}</div>
              <div class="card-sub">Confidence: {dph_conf}%</div>
            </div>
            <div class="card" style="border-color:#5a1a1a">
              <div class="card-lbl">Distribution Risk Score</div>
              <div class="card-val" style="color:{d_scolor}">{d_score}/100</div>
              <div class="bar-bg"><div class="bar-fill" style="background:{d_scolor};width:{d_score}%"></div></div>
              <div class="card-sub">{d_label}</div>
            </div>
          </div>
          {d_event_block}
          <br>
          <table>
            <thead><tr><th>Factor</th><th style="text-align:right">Points</th></tr></thead>
            <tbody>
              {d_score_rows}
              <tr style="border-top:2px solid #FF3333">
                <td><strong>Total Risk Score</strong></td>
                <td style="text-align:right">
                  <strong style="color:{d_scolor}">{d_score}/100</strong>
                </td>
              </tr>
            </tbody>
          </table>
        </div>"""

    # ── Alert bar ─────────────────────────────────────────────
    violated = (phase_letter == "!")
    if violated:
        sc_low  = sc["price_low"] if sc else 0
        drop    = (sc_low - latest_close) / sc_low * 100 if sc_low else 0
        alert   = (
            f"<div class='alert alert-dist'>"
            f"🚨 <strong>STRUCTURE VIOLATED</strong> — Current price "
            f"<strong>{_p(latest_close)}</strong> is "
            f"<strong>{drop:.1f}% below</strong> the SC low "
            f"<strong>({_p(sc_low)})</strong>. "
            f"The accumulation thesis is <strong>invalidated</strong>. "
            f"This is likely a Wyckoff markdown / re-distribution. "
            f"Do not treat prior Phase D/SOS signals as active."
            f"</div>"
        )
    elif has_downtrend:
        alert = (f"<div class='alert alert-ok'>✅ Prior downtrend confirmed "
                 f"({decline_pct:.1f}% decline). Valid accumulation candidate.</div>")
    else:
        alert = ("<div class='alert alert-warn'>⚠️ No significant prior downtrend detected. "
                 "Wyckoff accumulation requires a preceding markdown phase.</div>")

    # ══════════════════════════════════════════════════════════
    # Full HTML
    # ══════════════════════════════════════════════════════════
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Wyckoff Analysis — {ticker}</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: 'Segoe UI', Arial, sans-serif;
      background: #0d1117; color: #e6edf3; line-height: 1.6;
    }}
    /* ── Header ── */
    .hdr {{
      background: linear-gradient(135deg,#161b22,#21262d);
      padding: 20px 32px; border-bottom: 1px solid #30363d;
      display: flex; justify-content: space-between; align-items: center;
    }}
    .hdr h1 {{ font-size: 1.6rem; color: #58a6ff; }}
    .hdr .meta {{ color: #8b949e; font-size: .85rem; margin-top: 4px; }}
    /* ── Layout ── */
    .wrap {{ max-width: 1200px; margin: 0 auto; padding: 24px 16px; }}
    /* ── Cards ── */
    .cards {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 16px; margin-bottom: 24px;
    }}
    .card {{
      background: #161b22; border: 1px solid #30363d;
      border-radius: 8px; padding: 20px;
    }}
    .card-lbl {{ font-size:.72rem; color:#8b949e;
                 text-transform:uppercase; letter-spacing:.05em; }}
    .card-val {{ font-size:1.6rem; font-weight:700; margin-top:4px; }}
    .card-sub {{ font-size:.78rem; color:#8b949e; margin-top:4px; }}
    /* ── Phase circle ── */
    .circle {{
      display:inline-flex; align-items:center; justify-content:center;
      background:{pcolor}; color:#000; font-weight:800;
      font-size:2rem; width:56px; height:56px; border-radius:50%;
      margin-bottom:6px;
    }}
    /* ── Score bar ── */
    .bar-bg {{ background:#21262d; border-radius:4px; height:10px; margin-top:8px; }}
    .bar-fill {{ background:{scolor}; height:100%; border-radius:4px; width:{score}%; }}
    /* ── Section ── */
    .section {{
      background:#161b22; border:1px solid #30363d;
      border-radius:8px; padding:20px; margin-bottom:20px;
    }}
    .section h2 {{
      font-size:1rem; color:#58a6ff; margin-bottom:14px;
      padding-bottom:8px; border-bottom:1px solid #30363d;
    }}
    /* ── Tables ── */
    table {{ width:100%; border-collapse:collapse; font-size:.86rem; }}
    th {{
      background:#21262d; color:#8b949e; padding:9px 12px;
      text-align:left; font-size:.76rem; text-transform:uppercase;
    }}
    td {{ padding:9px 12px; border-bottom:1px solid #21262d; vertical-align:top; }}
    tr:hover td {{ background:#1c2128; }}
    /* ── Badges ── */
    .badge {{
      display:inline-block; padding:2px 7px; border-radius:10px;
      font-size:.68rem; font-weight:700; letter-spacing:.04em;
    }}
    .b-ps     {{ background:#483d8b; color:#fff; }}
    .b-sc     {{ background:#8b0000; color:#fff; }}
    .b-ar     {{ background:#006400; color:#fff; }}
    .b-st     {{ background:#5c4033; color:#ffe0b2; }}
    .b-spring {{ background:#1a237e; color:#90caf9; }}
    .b-sos    {{ background:#1b5e20; color:#a5d6a7; }}
    .b-lps    {{ background:#0d47a1; color:#90caf9; }}
    .b-buec   {{ background:#004d40; color:#80cbc4; }}
    /* ─ Distribution badges ─ */
    .b-bc     {{ background:#7b1a1a; color:#ffd7d7; }}
    .b-dar    {{ background:#5c2000; color:#ffcc99; }}
    .b-ut     {{ background:#7a3500; color:#ffd5a0; }}
    .b-utad   {{ background:#6b2000; color:#ffc8a0; }}
    .b-sow    {{ background:#0d2150; color:#9db4ff; }}
    .b-lpsy   {{ background:#4a0060; color:#e0b0ff; }}
    .alert-dist {{ background:#2d0a0a; border-left:4px solid #FF3333; color:#ffd7d7; }}
    /* ── Alert ── */
    .alert {{ padding:12px 16px; border-radius:6px; margin-bottom:20px; font-size:.9rem; }}
    .alert-ok   {{ background:#0a2a0a; border-left:4px solid #00C851; color:#a5d6a7; }}
    .alert-warn {{ background:#2d1f00; border-left:4px solid #FFA500; color:#e0c9a6; }}
    .alert-info {{ background:#0d2137; border-left:4px solid #58a6ff; color:#cdd9e5; }}
    /* ── Checklist ── */
    .chklist {{ list-style:none; }}
    .chklist li {{ display:flex; align-items:center; gap:10px; padding:5px 0; }}
    .check {{ color:#00C851; font-weight:700; }}
    .cross  {{ color:#FF6B6B; font-weight:700; }}
    /* ── Grid 2 ── */
    .grid2 {{
      display:grid; grid-template-columns:1fr 1fr; gap:12px;
      border:1px dashed #30363d; border-radius:6px; padding:14px;
    }}
    .kv label {{ display:block; font-size:.72rem; color:#8b949e; }}
    .kv span  {{ font-size:1.1rem; font-weight:600; }}
    /* ── Footer ── */
    .footer {{ color:#8b949e; font-size:.78rem; text-align:center; padding:20px; }}
  </style>
</head>
<body>

<div class="hdr">
  <div>
    <h1>📊 Wyckoff Accumulation Analyzer</h1>
    <div class="meta">
      Ticker: <strong style="color:#e6edf3">{ticker}</strong> &nbsp;|&nbsp;
      Report: <strong style="color:#e6edf3">{datetime.now():%d %b %Y %H:%M}</strong>
      &nbsp;|&nbsp; Latest: <strong style="color:#58a6ff">{_p(latest_close)}</strong>
      ({_d(latest_date)})
    </div>
  </div>
  <div style="color:#8b949e;font-size:.78rem;text-align:right">
    Data via yfinance<br>Method: Wyckoff (1930)
  </div>
</div>

<div class="wrap">

  {alert}

  <!-- Summary cards -->
  <div class="cards">
    <div class="card">
      <div class="card-lbl">Current Phase</div>
      <div class="circle">{phase_letter}</div>
      <div class="card-val" style="font-size:.9rem;color:{pcolor}">{phase_desc}</div>
      <div class="card-sub">Confidence: {confidence}%</div>
    </div>
    <div class="card">
      <div class="card-lbl">Accumulation Score</div>
      <div class="card-val" style="color:{scolor}">{score}/100</div>
      <div class="bar-bg"><div class="bar-fill"></div></div>
      <div class="card-sub">{score_info['label']}</div>
    </div>
    <div class="card">
      <div class="card-lbl">Trading Range</div>
      <div class="card-val" style="font-size:1rem">
        {_p(tr_low)} — {_p(tr_high)}
      </div>
      <div class="card-sub">SC low → AR high</div>
    </div>
    <div class="card">
      <div class="card-lbl">Events Detected</div>
      <div class="card-val">{
        sum([bool(ps), bool(sc), bool(ar), len(sts),
             bool(spring), bool(sos), len(lps), bool(buec)])
      }</div>
      <div class="card-sub">PS, SC, AR, STs, Spring, SOS, LPS, BUEC</div>
    </div>
  </div>

  <!-- Event timeline -->
  <div class="section">
    <h2>🗓️ Wyckoff Event Timeline</h2>
    {event_block}
  </div>

  {tr_block}

  {pb_block}

  <!-- Accumulation checklist -->
  <div class="section">
    <h2>✅ Wyckoff Accumulation Checklist</h2>
    <ul class="chklist">{checklist}</ul>
  </div>

  <!-- Score breakdown -->
  <div class="section">
    <h2>📊 Score Breakdown</h2>
    <table>
      <thead><tr><th>Factor</th><th style="text-align:right">Points</th></tr></thead>
      <tbody>
        {score_rows}
        <tr style="border-top:2px solid #58a6ff">
          <td><strong>Total</strong></td>
          <td style="text-align:right">
            <strong style="color:{scolor}">{score}/100</strong>
          </td>
        </tr>
      </tbody>
    </table>
  </div>

  <!-- Recent volume -->
  <div class="section">
    <h2>📈 Recent Volume Activity (Last 5 Bars)</h2>
    <table>
      <thead><tr>
        <th>Date</th><th>Close</th><th>Change</th><th>Volume</th><th>vs Avg</th>
      </tr></thead>
      <tbody>{vol5}</tbody>
    </table>
  </div>

  {dist_section}

  <div class="alert alert-info">
    <strong>⚠️ Disclaimer:</strong> This tool provides algorithmic approximations of
    Wyckoff events for educational and research purposes only. Wyckoff analysis is
    inherently interpretive and requires human judgment. Do not use this as the sole
    basis for investment decisions. Consult a SEBI-registered financial advisor
    before trading. Past accumulation patterns do not guarantee future markup.
  </div>

</div>

<div class="footer">
  Wyckoff Method (1930) | Data: Yahoo Finance |
  Generated {datetime.now():%d %b %Y %H:%M} | For research use only
</div>

</body>
</html>"""
    return html


# ══════════════════════════════════════════════════════════════
# 12. MAIN PIPELINE
# ══════════════════════════════════════════════════════════════
_PHASE_B_EMPTY = {"quality": "N/A", "score": 0,
                  "vol_contraction": False,
                  "avg_vol_down": 0, "avg_vol_up": 0,
                  "num_sts": 0, "duration_bars": 0}


def reconcile(sc: Optional[Dict], bc: Optional[Dict],
              phase_info: Tuple, score_info: Dict,
              dist_phase_info: Tuple, dist_score_info: Dict) -> Dict:
    """
    Collapse the accumulation and distribution readings into one verdict.

    The two passes are independent and can otherwise both fire — the analyzer
    previously reported "Phase C / Strong accumulation" and "Phase E / Confirmed
    markdown" for the same stock on the same day.

    Whichever climax is more recent anchors the live structure; the other one
    resolved earlier and is reported as history, not as current risk.
    """
    if sc and bc:
        bias = "accumulation" if sc["idx"] > bc["idx"] else "distribution"
    elif sc:
        bias = "accumulation"
    elif bc:
        bias = "distribution"
    else:
        bias = "none"

    if bias == "distribution":
        live, live_score = dist_phase_info, dist_score_info
        prior, prior_score, prior_kind = phase_info, score_info, "accumulation"
        prior_anchor = sc
    else:
        live, live_score = phase_info, score_info
        prior, prior_score, prior_kind = dist_phase_info, dist_score_info, "distribution"
        prior_anchor = bc

    superseded = None
    if bias in ("accumulation", "distribution") and prior_anchor is not None:
        superseded = {
            "kind":   prior_kind,
            "phase":  prior[0],
            "desc":   prior[1],
            "score":  prior_score["total"],
            "date":   prior_anchor["date"],
            "note":   f"{prior_kind.capitalize()} structure resolved before the "
                      f"current one began — history, not live risk",
        }

    return {
        "bias":       bias,
        "phase":      live[0],
        "desc":       live[1],
        "confidence": live[2],
        "score":      live_score["total"],
        "label":      live_score["label"],
        "superseded": superseded,
    }


def run_detectors(df: pd.DataFrame) -> Dict:
    """
    Run the full detector chain over a metrics-annotated frame. No I/O.

    Split out of analyze() so the same chain can be replayed over historical
    slices by walk_forward() — analyze() keeps the printing and reporting.

    `df` must already have been through compute_metrics().
    """
    # SC and BC are both detected against the full frame first -- each must see the
    # whole series to find its true climax bar. Only the *downstream* event chains
    # (AR/STs/spring/SOS/LPS/BUEC on the accumulation side; dist-AR/UTs/UTAD/SOW/LPSY
    # on the distribution side) are bounded below, symmetrically, to the bars each
    # structure may legitimately claim.
    sc = detect_sc(df)
    bc = detect_bc(df)
    has_dt, decline = detect_prior_downtrend(df, sc["idx"] if sc else None)

    # A structure may not claim bars belonging to a later structure. When the BC is
    # newer than the SC, the accumulation cycle already resolved into the rally that
    # produced the BC, so its downstream events are searched only up to the BC --
    # otherwise detect_sos/detect_lps/detect_buec can reach past it and report bars
    # from the new distribution episode (including the BC's own high-volume bullish
    # bar) as continued markup. Left unbounded, this let classify_phase's tail(10)
    # check fire a false Phase E right as a stock topped into distribution, and let
    # the accumulation `phase`/`score` fields (the published contract read by
    # external callers) disagree with the correctly-biased `verdict`. Mirrors the
    # dist_frame bounding below; .iloc[:n] preserves positional indices, so every
    # returned idx stays valid against the full frame.
    acc_frame = df
    if sc and bc and bc["idx"] > sc["idx"]:
        acc_frame = df.iloc[:bc["idx"]]

    events: Dict = {"sc": sc}
    phase_b = dict(_PHASE_B_EMPTY)

    if sc:
        events["ps"] = detect_ps(acc_frame, sc["idx"])
        ar = detect_ar(acc_frame, sc["idx"])
        events["ar"] = ar

        if ar:
            sc_low, ar_high = sc["price_low"], ar["price_high"]

            sts = detect_sts(acc_frame, sc["idx"], ar["idx"], sc_low, ar_high)
            events["sts"] = sts
            phase_b = analyze_phase_b(acc_frame, sc["idx"], ar["idx"], sts)

            # Spring search starts from AR+1 (can occur anytime after the AR,
            # even before all STs are done — it's identified by actually
            # breaking BELOW sc_low, which STs by definition do NOT do)
            s_from = ar["idx"] + 1
            spring = detect_spring(acc_frame, sc_low, ar_high, s_from)
            events["spring"] = spring

            d_from = spring["idx"] + 1 if spring else s_from
            sos = detect_sos(acc_frame, ar_high, d_from)
            # A breakout that fell back into the range is history, not a live SOS:
            # keep it apart so neither the phase nor the score counts it.
            if sos and breakout_failed(acc_frame, ar_high):
                events["failed_sos"], sos = sos, None
            events["sos"] = sos
            if sos:
                events["lps"] = detect_lps(acc_frame, sos["idx"], ar_high)
                events["buec"] = detect_buec(acc_frame, sos["idx"], ar_high)
            else:
                events["lps"] = []
                events["buec"] = None
        else:
            for k in ("sts", "spring", "sos", "lps", "buec"):
                events[k] = [] if k in ("sts", "lps") else None
    else:
        for k in ("ps", "ar", "spring", "sos", "buec"):
            events[k] = None
        events["sts"] = []
        events["lps"] = []

    # ── Distribution analysis ─────────────────────────────────
    dist_events: Dict = {}
    has_ut = False

    # Symmetric case: when the BC precedes the SC, the distribution already
    # resolved into the decline that produced the SC, so its events are searched
    # only up to the SC — otherwise detect_sow reaches past it and reports
    # new-structure markdown bars as part of the old distribution.
    dist_frame = df
    if sc and bc and bc["idx"] < sc["idx"]:
        dist_frame = df.iloc[:sc["idx"]]

    if bc:
        has_ut, _ = detect_prior_uptrend(dist_frame, bc["idx"])
        dist_events["bc"] = bc
        dist_ar = detect_dist_ar(dist_frame, bc["idx"])
        dist_events["ar"] = dist_ar
        if dist_ar:
            dist_events["uts"] = detect_uts(dist_frame, bc["idx"], bc["price_high"])
            dist_events["utad"] = detect_utad(dist_frame, bc["idx"], bc["price_high"])
            sow = detect_sow(dist_frame, bc["idx"], dist_ar["price_low"])
            dist_events["sow"] = sow
            dist_events["lpsy"] = (detect_lpsy(dist_frame, sow["idx"],
                                               dist_ar["price_low"])
                                   if sow else None)
        else:
            dist_events.update({"uts": [], "utad": None, "sow": None, "lpsy": None})

    # classify_phase's tail(10)/latest-close checks are bounded the same way as the
    # events feeding it (acc_frame above), so a newer BC can't leak into the
    # accumulation phase read either.
    phase_info      = classify_phase(events, acc_frame)
    score_info      = accumulation_score(events, phase_b, has_dt, phase_letter=phase_info[0])
    dist_phase_info = classify_dist_phase(dist_events, dist_frame)
    dist_score_info = distribution_score(dist_events, has_ut, phase_letter=dist_phase_info[0])

    return {
        "events":       events,
        "phase_b":      phase_b,
        "has_downtrend": has_dt,
        "decline":      decline,
        "phase_info":   phase_info,
        "score_info":   score_info,
        "dist_events":  dist_events,
        "has_uptrend":  has_ut,
        "dist_phase_info": dist_phase_info,
        "dist_score_info": dist_score_info,
        "verdict":      reconcile(sc, bc, phase_info, score_info,
                                  dist_phase_info, dist_score_info),
    }


def walk_forward(df: pd.DataFrame, step: int = 5,
                 start: Optional[int] = None) -> List[Dict]:
    """
    Replay the detector chain over expanding slices of `df`, as if the tool had
    been run on each historical date.

    Computing metrics once and slicing is safe: every rolling window is
    backward-looking, so bar i's vol_ratio/range_avg depend only on bars <= i.

    Note that detect_spring and detect_sos both need forward bars to confirm, so
    neither can fire within the last SPRING_RECOVER_BARS of any slice. The
    resulting confirmation lag is by design, not a defect.

    Returns one row per observation, each with the phase letter and the SC anchor
    date — the anchor is what distinguishes a real phase transition from the SC
    silently re-anchoring to a different bar.
    """
    if start is None:
        start = max(VOL_WINDOW + 60, len(df) - 130)

    rows: List[Dict] = []
    prev = None
    for end in range(start, len(df) + 1, step):
        sub = df.iloc[:end]
        res = run_detectors(sub)
        sc = res["events"].get("sc")
        anchor = pd.Timestamp(sc["date"]).date() if sc else None
        letter = res["phase_info"][0]
        state = (letter, anchor)
        rows.append({
            "asof":       sub.index[-1].date(),
            "phase":      letter,
            "sc_anchor":  anchor,
            "close":      float(sub["Close"].iloc[-1]),
            "score":      res["score_info"]["total"],
            "dist_phase": res["dist_phase_info"][0],
            "changed":    prev is not None and state != prev,
        })
        prev = state
    return rows


def print_walk_forward(rows: List[Dict]) -> None:
    """Render walk_forward() output as a table with change markers."""
    print(f"\n{'as-of':<12}{'phase':<7}{'SC anchor':<13}"
          f"{'close':>9}{'score':>7}{'dist':>6}")
    print("─" * 60)
    for r in rows:
        print(f"{str(r['asof']):<12}{r['phase']:<7}{str(r['sc_anchor']):<13}"
              f"{r['close']:>9.2f}{r['score']:>7}{r['dist_phase']:>6}"
              f"{'   ← CHANGED' if r['changed'] else ''}")
    flips = sum(r["changed"] for r in rows)
    print("─" * 60)
    print(f"{flips} state change(s) across {len(rows)} observations")


def analyze(ticker: str, period: str = "2y",
            output: Optional[str] = None,
            refresh: bool = False,
            max_age_days: Optional[float] = CACHE_MAX_AGE_DAYS) -> Dict:
    """
    Run the full Wyckoff accumulation analysis pipeline.
    Returns a result dict and writes an HTML report to disk.

    Raises WyckoffDataError if the ticker's data cannot be obtained.
    """
    bar = "=" * 60
    print(f"\n{bar}\n  Wyckoff Accumulation Analyzer  —  {ticker}\n{bar}")
    print(f"  Fetching {period} of data …")

    df = fetch_data(ticker, period, refresh=refresh, max_age_days=max_age_days)
    df = compute_metrics(df)
    print(f"  ✔ {len(df)} bars  "
          f"({df.index[0].date()} → {df.index[-1].date()})")

    res = run_detectors(df)
    events, phase_b = res["events"], res["phase_b"]
    has_dt, decline = res["has_downtrend"], res["decline"]

    sc = events["sc"]
    if sc:
        print(f"  ✔ SC   {sc['date'].date()}  "
              f"low={sc['price_low']:.2f}  vol={sc['vol_ratio']:.1f}× avg")
    else:
        print("  ✖ No SC detected")

    print(f"  {'✔' if has_dt else '⚠'} Prior downtrend: "
          f"{'Yes' if has_dt else 'No'}  ({decline:.1f}% decline)")

    ps, ar = events.get("ps"), events.get("ar")
    if ps:
        print(f"  ✔ PS   {ps['date'].date()}  low={ps['price_low']:.2f}")
    if ar:
        print(f"  ✔ AR   {ar['date'].date()}  "
              f"high={ar['price_high']:.2f}  (+{ar['rally_pct']:.1f}%)")
        print(f"  ✔ {len(events['sts'])} Secondary Test(s)")
        print(f"  ✔ Phase B quality: {phase_b['quality']}")

    spring = events.get("spring")
    if spring:
        print(f"  ✔ Spring {spring['date'].date()}  "
              f"low={spring['price_low']:.2f}  "
              f"break={spring['break_pct']:.1f}%")

    sos = events.get("sos")
    if sos:
        print(f"  ✔ SOS  {sos['date'].date()}  "
              f"close={sos['price_close']:.2f}  "
              f"+{sos['breakout_pct']:.1f}% above AR")
        print(f"  ✔ {len(events['lps'])} LPS detected")
        if events.get("buec"):
            print(f"  ✔ BUEC {events['buec']['date'].date()}")
    elif events.get("failed_sos"):
        print(f"  ⚠ Breakout of {events['failed_sos']['date'].date()} failed — price is back in the range")

    phase_info  = res["phase_info"]
    score_info  = res["score_info"]
    dist_events = res["dist_events"]
    dist_phase_info = res["dist_phase_info"]
    dist_score_info = res["dist_score_info"]

    verdict = res["verdict"]

    if dist_events.get("bc") and verdict["bias"] == "distribution":
        print(f"\n  📉 Distribution Risk : {dist_phase_info[0]} — {dist_phase_info[1]}")
        print(f"     Risk Score : {dist_score_info['total']}/100  ({dist_score_info['label']})")

    sup = verdict["superseded"]
    if sup:
        print(f"\n  🕓 Superseded {sup['kind']} structure: "
              f"{sup['phase']} — {sup['desc']}  ({sup['score']}/100)")
        print(f"     Anchored {pd.Timestamp(sup['date']).date()} — {sup['note']}")

    print(f"\n  🧭 VERDICT : {verdict['bias'].upper()}  "
          f"{verdict['phase']} — {verdict['desc']}")
    print(f"     Score : {verdict['score']}/100  ({verdict['label']})")

    print(f"\n  📍 PHASE  : {phase_info[0]} — {phase_info[1]}")
    if phase_info[0] == "!":
        sc_low = events["sc"]["price_low"]
        latest = float(df["Close"].iloc[-1])
        print(f"  🚨 STRUCTURE VIOLATED: close={latest:.2f} < SC low={sc_low:.2f} "
              f"({(sc_low - latest) / sc_low * 100:.1f}% below). "
              f"Accumulation invalidated.")
    else:
        print(f"  🎯 Confidence : {phase_info[2]}%")
    print(f"  📊 Score  : {score_info['total']}/100  ({score_info['label']})")

    print("\n  Generating HTML report …")
    html = generate_html(ticker, df, events, phase_info, score_info,
                         phase_b, has_dt, decline,
                         dist_events, dist_phase_info, dist_score_info)

    if output is None:
        safe = ticker.replace(".", "_").replace("/", "_")
        output = str(OUTPUT_DIR / f"wyckoff_{safe}_"
                     f"{datetime.now():%Y%m%d_%H%M}.html")

    with open(output, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"  ✔ Report saved → {output}")
    print(bar + "\n")

    return {
        "ticker":      ticker,
        "as_of":       str(df.index[-1].date()),
        # `phase`/`score` remain the ACCUMULATION reading so existing callers keep
        # working. `verdict` is the reconciled single answer — prefer it in new code.
        "phase":       phase_info[0],
        "phase_desc":  phase_info[1],
        "confidence":  phase_info[2],
        "score":       score_info["total"],
        "score_label": score_info["label"],
        "verdict":     verdict,
        "bias":        verdict["bias"],
        "dist_phase":  dist_phase_info[0],
        "dist_score":  dist_score_info["total"],
        "events":      events,
        "dist_events": dist_events,
        "report":      output,
    }


# ══════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════
def main():
    p = argparse.ArgumentParser(
        description="Wyckoff Accumulation Analyzer — Indian Stocks (NSE/BSE)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python wyckoff_accumulation_analyzer.py RELIANCE.NS
  python wyckoff_accumulation_analyzer.py TCS.NS --period 3y
  python wyckoff_accumulation_analyzer.py INFY.NS --output my_report.html
  python wyckoff_accumulation_analyzer.py 500325.BO --period 1y

NSE tickers → append .NS   (e.g. HDFCBANK.NS, WIPRO.NS, TATASTEEL.NS)
BSE tickers → append .BO   (e.g. 500325.BO)
        """,
    )
    p.add_argument("ticker",   help="Stock ticker (e.g. RELIANCE.NS)")
    p.add_argument("--period", default="2y",
                   help="Data period: 1y, 2y, 3y  [default: 2y]")
    p.add_argument("--output", default=None,
                   help="Output HTML file path  [default: auto-named]")
    p.add_argument("--refresh", action="store_true",
                   help="Force re-download from yfinance, ignoring SQLite cache")
    p.add_argument("--walk-forward", nargs="?", type=int, const=5, default=None,
                   metavar="STEP",
                   help="Replay the detectors over historical slices instead of "
                        "analysing only the latest bar, showing how the phase and "
                        "SC anchor evolved. Optional step in bars [default: 5]")
    p.add_argument("--max-cache-age", type=float, default=CACHE_MAX_AGE_DAYS,
                   metavar="DAYS",
                   help=f"Re-download cached data older than this many days. "
                        f"Use -1 to accept the cache at any age (offline) "
                        f"[default: {CACHE_MAX_AGE_DAYS}]")
    args = p.parse_args()

    max_age = None if args.max_cache_age < 0 else args.max_cache_age

    try:
        if args.walk_forward is not None:
            df = compute_metrics(fetch_data(args.ticker, args.period,
                                            refresh=args.refresh,
                                            max_age_days=max_age))
            print(f"\n  Walk-forward replay — {args.ticker}  "
                  f"({len(df)} bars, step={args.walk_forward})")
            print_walk_forward(walk_forward(df, step=args.walk_forward))
            return

        result = analyze(args.ticker, args.period, args.output,
                         refresh=args.refresh, max_age_days=max_age)
    except WyckoffDataError as exc:
        sys.exit(f"[ERROR] {exc}")
    print("RESULT")
    print(f"  Ticker : {result['ticker']}")
    print(f"  Phase  : {result['phase']} — {result['phase_desc']}")
    print(f"  Score  : {result['score']}/100  ({result['score_label']})")
    print(f"  Report : {result['report']}")


if __name__ == "__main__":
    main()
