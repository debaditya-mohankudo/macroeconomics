"""
Stock-tracker mechanical update pass (skill Steps 2, 4, 4a).

Usage:
    python -m stock_tracker.utils.update_run <slug>

Fetches an always-fresh live quote (own small uncached fetch, staged in
live_quote) plus cached OHLCV history (via wyckoff_accumulation_analyzer's
MultiIndex-safe fetch_data, fine being hours stale -- a year of past bars
barely changes), runs the Wyckoff analyzer, computes fib retracement levels
against the live close, and writes price_history/wyckoff_state/fib_levels
rows -- all only once the session has settled, and wyckoff_state and
fib_levels only if meaningfully changed from the prior row, per the
stock-tracker skill's hard rules.

live_quote and the historical fetch_data cache are deliberately decoupled:
"today's live number" and "a year of history for Wyckoff/fib swing
detection" have different freshness requirements, so sharing one cache/
freshness policy between them was the root cause of a same-day staleness
bug (task:741c7448) where a cached intraday snapshot silently missed a
later circuit-lock price move.

Explicitly out of scope (stays manual/interactive): delivery % (needs the NSE
Safari live-quote fallback for same-day data), news, sector relative-strength
judgment, and thesis-checkpoint narrative.
"""

import contextlib
import csv
import functools
import io
import json
import math
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

from stock_tracker.utils.db_init import init_db, load_config, read_prior_state
from stock_tracker.utils.fetch import http_get, http_post
from stock_tracker.utils.settled_close import fill_missing_close
from stock_tracker.utils.trading_date import (
    effective_trading_date,
    effective_trading_datetime,
    market_close,
    week_is_complete,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "wyckoff_analyzer"))
from wyckoff_accumulation_analyzer import CACHE_MAX_AGE_DAYS  # noqa: E402
from wyckoff_accumulation_analyzer import analyze as _analyze  # noqa: E402
from wyckoff_accumulation_analyzer import fetch_data as _fetch_data  # noqa: E402


def _progress_to_stderr(fn):
    """The analyzer prints its progress log to stdout; under the MCP stdio
    transport stdout is the JSON-RPC stream, so any such line makes the client
    fail to parse and the whole tool call errors out (`backend_missing`)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with contextlib.redirect_stdout(sys.stderr):
            return fn(*args, **kwargs)
    return wrapper


analyze = _progress_to_stderr(_analyze)
fetch_data = _progress_to_stderr(_fetch_data)

PHASE_LABELS = {
    "!": "Structure-Violated",
    "C?": "Accumulation-C-Unconfirmed",
    "?": "No-Pattern",
}

DIST_PHASE_LABELS = {
    "!": "Distribution-Invalidated",
    "?": "No-Distribution-Pattern",
}

FIB_RATIOS = (0.236, 0.382, 0.5, 0.618, 0.786)

DMA_WINDOWS = (10, 20, 50, 100, 200)

VPOC_BINS = 50  # equal-width price buckets across the period's range

VPOC_CHANGE_THRESHOLD_PCT = 0.01  # 1% move in vpoc_price required to write a new row


def _phase_label(phase_code: str, bias: str = "accumulation") -> str:
    if bias == "distribution":
        return DIST_PHASE_LABELS.get(phase_code, f"Distribution-{phase_code}")
    return PHASE_LABELS.get(phase_code, f"Accumulation-{phase_code}")


def event_note_parts(events: dict) -> list[str]:
    """One note per detected Wyckoff event. Every caller that reports events
    uses this list, so a new event type reaches all of them."""
    parts = []
    if events.get("spring"):
        s = events["spring"]
        parts.append(f"Spring {s['date'].date()} price={s['price_low']:.2f}")
    if events.get("sos"):
        s = events["sos"]
        parts.append(f"SOS {s['date'].date()} close={s['price_close']:.2f}")
    if events.get("failed_sos"):
        parts.append(f"Failed breakout {events['failed_sos']['date'].date()}")
    if events.get("lps"):
        parts.append(f"{len(events['lps'])} LPS detected")
    if events.get("buec"):
        parts.append(f"BUEC {events['buec']['date'].date()}")
    return parts


def _event_notes(events: dict) -> str:
    return "; ".join(event_note_parts(events)) or "No Spring/SOS/BUEC yet"


def _ohlc_missing(quote: dict) -> bool:
    """True if any of open/high/low/close is NaN/None (yfinance returns a
    partial bar with NaN OHLC but a real volume for a session whose
    settled data it hasn't ingested yet -- seen on HAPPSTMNDS.NS 2026-10-06)."""
    return any(
        quote.get(k) is None or (isinstance(quote[k], float) and math.isnan(quote[k]))
        for k in ("open", "high", "low", "close")
    )


def fetch_nse_settled_ohlc(ticker: str, target_date: date) -> dict:
    """
    Settled OHLC + traded qty for an NSE `.NS` ticker from NSE's
    sec_bhavdata_full CSV (same archive host as the MTO delivery file;
    http_get first, then curl for Akamai -- see `_fetch_via_curl`). Used by
    `update_price` when yfinance hands back a NaN OHLC bar. Raises ValueError
    for a non-NSE ticker or when the file/row isn't published yet.
    """
    if not ticker.endswith(".NS"):
        raise ValueError(f"'{ticker}' is not an NSE-listed ticker; no bhavcopy fallback")
    symbol = ticker[: -len(".NS")]
    url = f"https://nsearchives.nseindia.in/products/content/sec_bhavdata_full_{target_date.strftime('%d%m%Y')}.csv"
    try:
        text = http_get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"}).decode()
    except Exception:
        text = _fetch_via_curl(url)

    for line in text.splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) >= 11 and f[0] == symbol and f[1] == "EQ":
            return {
                "open": round(float(f[4]), 2),
                "high": round(float(f[5]), 2),
                "low": round(float(f[6]), 2),
                "close": round(float(f[8]), 2),
                "volume": int(f[10]),
            }
    raise ValueError(f"no bhavcopy EQ row for {symbol} on {target_date.isoformat()}")


def fetch_nasdaq_settled_ohlc(ticker: str, target_date: date) -> dict:
    """
    Settled OHLC + volume for a US-listed ticker from Nasdaq's historical
    quote API (keyless; works for NYSE names too). Used by `update_price`
    when yfinance hands back a NaN OHLC bar for a session it hasn't ingested
    yet (seen on NET 2026-10-06). Raises ValueError when the row isn't
    published yet. `todate` is one day past the target because Nasdaq can
    leave the `todate` session out (ANT 2026-12-14).
    """
    start = (target_date - timedelta(days=7)).isoformat()
    url = (
        f"https://api.nasdaq.com/api/quote/{ticker}/historical?assetclass=stocks"
        f"&fromdate={start}&todate={(target_date + timedelta(days=1)).isoformat()}&limit=10"
    )
    payload = json.loads(_fetch_via_curl(url))
    rows = ((payload.get("data") or {}).get("tradesTable") or {}).get("rows") or []
    want = target_date.strftime("%m/%d/%Y")

    def num(v: str) -> float:
        return float(v.replace("$", "").replace(",", ""))

    for r in rows:
        if r.get("date") == want:
            return {
                "open": round(num(r["open"]), 2),
                "high": round(num(r["high"]), 2),
                "low": round(num(r["low"]), 2),
                "close": round(num(r["close"]), 2),
                "volume": int(num(r["volume"])),
            }
    raise ValueError(f"no Nasdaq historical row for {ticker} on {target_date.isoformat()}")


def fetch_nasdaq_current(ticker: str) -> dict:
    """
    Latest trade from Nasdaq's quote API, including pre-market, after-hours and
    the overnight Global Trading Session, which `fetch_live_quote`'s daily bar
    does not show. For display only: never write it to price_history.
    `close` is the last 4 PM ET close and is None when Nasdaq sends none
    (the regular session). Raises ValueError when neither asset class has it.
    """
    def num(v):
        try:
            return float(v.replace("$", "").replace(",", ""))
        except (AttributeError, ValueError):
            return None

    # ETFs answer only under assetclass=etf; the wrong class returns data: null
    for assetclass in ("stocks", "etf"):
        url = f"https://api.nasdaq.com/api/quote/{ticker}/info?assetclass={assetclass}"
        data = json.loads(_fetch_via_curl(url)).get("data") or {}
        last = data.get("primaryData") or {}
        price = num(last.get("lastSalePrice"))
        if price is None:
            continue
        close = num((data.get("secondaryData") or {}).get("lastSalePrice"))
        return {
            "price": price,
            "time": last.get("lastTradeTimestamp"),
            "session": data.get("marketStatus"),
            "bid": num(last.get("bidPrice")),
            "ask": num(last.get("askPrice")),
            "close": close,
            "change_vs_close_pct": round((price / close - 1) * 100, 2) if close else None,
        }
    raise ValueError(f"no Nasdaq quote for {ticker}")


def fetch_live_quote(ticker: str) -> dict:
    """
    Always-fresh, uncached intraday quote -- deliberately NOT routed through
    wyckoff_accumulation_analyzer's fetch_data(), which caches a full
    period's OHLCV history and is fine being hours stale for that purpose
    (a year of past bars barely changes). "Today's live number" has a
    different freshness requirement than "a year of history for Wyckoff/fib
    swing detection", so it gets its own small, cheap fetch instead of
    sharing a freshness policy with the much larger cached fetch.

    `close_source` is "yahoo_quote" when the daily bar had no close and it was
    filled from Yahoo's quote (see settled_close.py), else "daily_bar".
    """
    tk = yf.Ticker(ticker)
    hist = tk.history(period="5d", auto_adjust=False)
    if hist.empty:
        raise ValueError(f"No live quote data for '{ticker}'")
    hist, filled = fill_missing_close(hist, tk.history_metadata)
    last = hist.iloc[-1]

    info = {}
    try:
        info = yf.Ticker(ticker).info
    except Exception:
        pass

    return {
        "date": str(hist.index[-1].date()),
        "open": round(float(last["Open"]), 2),
        "high": round(float(last["High"]), 2),
        "low": round(float(last["Low"]), 2),
        "close": round(float(last["Close"]), 2),
        "volume": int(last["Volume"]) if not math.isnan(float(last["Volume"])) else None,
        "pe_ratio": info.get("trailingPE"),
        "market_cap": info.get("marketCap"),
        "close_source": "yahoo_quote" if filled else "daily_bar",
    }


def update_price(db, ticker: str, exchange: str) -> dict:
    """
    Fetch an always-fresh live quote and stage it in live_quote (single row
    per ticker, overwritten every call) unconditionally. Only writes
    today's price_history row when the current session has actually closed
    -- during the exchange's own session hours, `fetch_live_quote` returns
    an intraday streaming quote, not the settled close, and persisting that
    into price_history has previously mislabeled a day's close (e.g. Paytm
    2026-08-20: an intraday snapshot diverged ~Rs16 from the real NSE
    settled close). `effective_trading_datetime(exchange=...).time()` is
    already exactly this signal: it equals `now` mid-session and collapses
    to that exchange's own close once the session is done for the day.

    Returns the live quote either way; `written_to_price_history` tells the
    caller whether price_history was actually updated this call.
    """
    quote = fetch_live_quote(ticker)
    session_dt = effective_trading_datetime(exchange=exchange)
    today = session_dt.date().isoformat()
    is_settled = session_dt.time() >= market_close(exchange)

    # yfinance can return a bar with NaN OHLC (real volume) for a session it
    # hasn't ingested yet. Never persist that: after the close, take the
    # settled bar from the exchange's own file (NSE bhavcopy / Nasdaq API). If
    # that fails, use the close fetch_live_quote took from Yahoo's quote; if
    # there is none either, skip the price_history write and say so.
    # A bar from any other session counts as missing too, however complete:
    # Yahoo can still be serving the previous session's bar.
    price_source = "yfinance"
    price_warning = None
    from_quote = quote.pop("close_source", None) == "yahoo_quote"  # price_source reports it
    problem = "yfinance OHLC is NaN"
    if quote["date"] != today:
        problem = f"Yahoo's latest bar is {quote['date']}, not {today}"
        blank = dict.fromkeys(("open", "high", "low", "close"), float("nan"))
        quote, from_quote = {**quote, **blank, "volume": None, "date": today}, False
    if from_quote and not is_settled:
        price_source = "yahoo_quote"
    elif from_quote or _ohlc_missing(quote):
        if is_settled:
            try:
                if exchange in US_EXCHANGES:
                    quote = {**quote, **fetch_nasdaq_settled_ohlc(ticker, session_dt.date())}
                    price_source = "nasdaq_api"
                else:
                    quote = {**quote, **fetch_nse_settled_ohlc(ticker, session_dt.date())}
                    price_source = "nse_bhavcopy"
            except Exception as e:
                src = "Nasdaq API" if exchange in US_EXCHANGES else "NSE bhavcopy"
                if from_quote and not _ohlc_missing(quote):
                    price_source = "yahoo_quote"
                    price_warning = f"daily bar had no close and the {src} fallback failed ({e}); close taken from Yahoo's quote"
                else:
                    is_settled = False
                    price_warning = f"{problem} and the {src} fallback failed ({e}); price_history NOT written"
        else:
            price_warning = f"{problem} (intraday); price_history not written"

    live_row = {**quote, "ticker": ticker, "fetched_at": datetime.now().isoformat()}
    db.execute(
        """INSERT OR REPLACE INTO live_quote
           (ticker, date, open, high, low, close, volume, pe_ratio, market_cap, fetched_at)
           VALUES (:ticker, :date, :open, :high, :low, :close, :volume, :pe_ratio, :market_cap, :fetched_at)""",
        live_row,
    )

    row = {**quote, "date": today}
    if is_settled:
        db.execute(
            """INSERT OR REPLACE INTO price_history
               (date, open, high, low, close, volume, pe_ratio, market_cap)
               VALUES (:date, :open, :high, :low, :close, :volume, :pe_ratio, :market_cap)""",
            row,
        )
    return {
        **row,
        "written_to_price_history": is_settled,
        "price_source": price_source,
        **({"warning": price_warning} if price_warning else {}),
    }


def fetch_wyckoff(ticker: str, period: str) -> dict:
    """
    Run the Wyckoff analyzer (network I/O via yfinance) and shape its output
    into the wyckoff_state row fields. Pure -- no db handle, no writes.
    """
    result = analyze(ticker, period=period)
    verdict = result.get("verdict") or {}
    bias = verdict.get("bias", "accumulation")
    if bias == "distribution":
        phase_code = verdict.get("phase", "?")
        score = verdict.get("score", 0)
        confidence = verdict.get("confidence", 0)
    else:
        phase_code = result.get("phase", "?")
        score = result.get("score", 0)
        confidence = result.get("confidence", 0)
    phase_label = _phase_label(phase_code, bias)
    events = result.get("events", {})
    sc, ar = events.get("sc"), events.get("ar")
    return {
        "phase": phase_label,
        "score": score,
        "confidence": confidence,
        "support_level": round(sc["price_low"], 2) if sc else None,
        "resistance_level": round(ar["price_high"], 2) if ar else None,
        "notes": _event_notes(events),
        "as_of": result.get("as_of"),
    }


def write_wyckoff(db, computed: dict, prior_wyckoff: dict, exchange: str, settled: bool) -> dict:
    """
    Write wyckoff_state from an already-computed fetch_wyckoff() result, only
    if phase changed, score moved >=10, or support/resistance moved >=2% from
    the prior row and the session has `settled`. Returns
    {"written": bool, "result": {...}}.
    """
    phase_label = computed["phase"]
    score = computed["score"]
    confidence = computed["confidence"]
    support = computed["support_level"]
    resistance = computed["resistance_level"]
    notes = computed["notes"]

    changed = True
    if prior_wyckoff:
        phase_same = prior_wyckoff.get("phase") == phase_label
        score_same = abs((prior_wyckoff.get("score") or 0) - score) < 10
        prior_support = prior_wyckoff.get("support_level")
        prior_resistance = prior_wyckoff.get("resistance_level")
        support_same = (
            prior_support is None or support is None
            or abs(support - prior_support) / prior_support < 0.02
        )
        resistance_same = (
            prior_resistance is None or resistance is None
            or abs(resistance - prior_resistance) / prior_resistance < 0.02
        )
        changed = not (phase_same and score_same and support_same and resistance_same)

    written = changed and settled
    if written:
        today = effective_trading_date(exchange=exchange).isoformat()
        db.execute(
            """INSERT OR REPLACE INTO wyckoff_state
               (date, phase, score, confidence, support_level, resistance_level, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (today, phase_label, score, confidence, support, resistance, notes),
        )

    return {"written": written, "result": computed}


def update_fib(db, df: pd.DataFrame, live_quote: dict, prior_fib: dict, exchange: str, settled: bool) -> dict:
    """
    Compute fib retracement levels from the swing high/low over the fetched
    period, and write fib_levels only if the session has `settled` and the
    swing high/low changed or the nearest-level distance moved >=0.5pp from
    the prior row.

    Uses live_quote's close (not df's, possibly cache-stale) for the
    distance_pct calculation -- that number is only meaningful against the
    true current price. Also widens the swing high/low with today's live
    high/low in case the cached df's last row understates today's actual
    range (e.g. a fresh intraday extreme the cache hasn't caught up to yet).

    Returns {"written": bool, "swing_reset": bool, "result": {...}}.
    "written" also covers a distance-only move; "swing_reset" is true only
    when a prior row exists and its swing high or low differs.
    """
    close = float(live_quote["close"])
    today_str = live_quote["date"]

    df_swing_high_idx = df["High"].idxmax()
    df_swing_low_idx = df["Low"].idxmin()
    df_swing_high = float(df.loc[df_swing_high_idx, "High"])
    df_swing_low = float(df.loc[df_swing_low_idx, "Low"])

    if float(live_quote["high"]) >= df_swing_high:
        swing_high, swing_high_date = float(live_quote["high"]), today_str
    else:
        swing_high, swing_high_date = df_swing_high, str(df_swing_high_idx.date())

    if float(live_quote["low"]) <= df_swing_low:
        swing_low, swing_low_date = float(live_quote["low"]), today_str
    else:
        swing_low, swing_low_date = df_swing_low, str(df_swing_low_idx.date())

    swing_high_idx = pd.Timestamp(swing_high_date)
    swing_low_idx = pd.Timestamp(swing_low_date)
    direction = "uptrend" if swing_low_idx < swing_high_idx else "downtrend"
    span = swing_high - swing_low

    def level(pct: float) -> float:
        if direction == "uptrend":
            return round(swing_high - span * pct, 2)
        return round(swing_low + span * pct, 2)

    levels = {r: level(r) for r in FIB_RATIOS}
    nearest_label, nearest_price = min(levels.items(), key=lambda kv: abs(kv[1] - close))
    distance_pct = round(abs(nearest_price - close) / close * 100, 2)

    changed = True
    swing_reset = False
    if prior_fib:
        swing_same = (
            prior_fib.get("swing_high") == round(swing_high, 2)
            and prior_fib.get("swing_low") == round(swing_low, 2)
        )
        prior_distance = prior_fib.get("distance_pct")
        distance_same = prior_distance is not None and abs(distance_pct - prior_distance) < 0.5
        changed = not (swing_same and distance_same)
        swing_reset = not swing_same

    written = changed and settled
    if written:
        today = effective_trading_date(exchange=exchange).isoformat()
        db.execute(
            """INSERT OR REPLACE INTO fib_levels
               (date, swing_high, swing_low, swing_high_date, swing_low_date, direction,
                level_236, level_382, level_500, level_618, level_786,
                nearest_level, nearest_level_price, distance_pct, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                today, round(swing_high, 2), round(swing_low, 2),
                str(swing_high_idx.date()), str(swing_low_idx.date()), direction,
                levels[0.236], levels[0.382], levels[0.5], levels[0.618], levels[0.786],
                f"{nearest_label:.3f}", nearest_price, distance_pct, None,
            ),
        )

    return {
        "written": written,
        "swing_reset": swing_reset,
        "result": {
            "swing_high": round(swing_high, 2),
            "swing_low": round(swing_low, 2),
            "direction": direction,
            "levels": levels,
            "nearest_level": f"{nearest_label:.3f}",
            "nearest_level_price": nearest_price,
            "distance_pct": distance_pct,
        },
    }


def update_dma(db, df: pd.DataFrame, live_quote: dict, prior_dma: dict, exchange: str, settled: bool) -> dict:
    """
    Compute 10/20/50/100/200-day moving averages from the fetched close
    series (widened with today's live close in case the cached df's last
    row is stale, same trick update_fib uses for swing high/low), and write
    dma_levels only if the session has `settled` and the 20/50 crossover
    state flips or the 20-vs-50 gap moved >=1pp from the prior row -- the
    crossover approach/cross is the signal that matters, not the daily wobble
    of the averages themselves.

    Needs >=200 daily bars for the 200DMA to be meaningful; shorter windows
    degrade gracefully (rolling mean is just None until enough data exists).

    Returns {"written": bool, "result": {...}}.
    """
    close = float(live_quote["close"])
    today_str = live_quote["date"]

    closes = df["Close"].copy()
    last_idx = closes.index[-1]
    if pd.Timestamp(today_str) > last_idx:
        closes.loc[pd.Timestamp(today_str)] = close
    else:
        closes.loc[last_idx] = close  # live close is fresher than the cached day's bar

    # Don't compute a window the fetched history can't actually support --
    # e.g. a config with wyckoff_period < 200d, or a recently-listed stock,
    # would otherwise get a silently-NaN 200DMA that's indistinguishable
    # from "not enough data yet" vs "genuinely no signal".
    n = len(closes)
    dmas = {}
    for w in DMA_WINDOWS:
        if n < w:
            dmas[w] = None
            continue
        val = closes.rolling(w).mean().iloc[-1]
        dmas[w] = round(float(val), 2) if pd.notna(val) else None

    if dmas[20] is None or dmas[50] is None:
        return {
            "written": False,
            "result": {"error": f"insufficient history for 20/50 DMA ({n} bars available)"},
        }

    def vs(level):
        return None if level is None else ("above" if close > level else "below")

    price_vs_20 = vs(dmas[20])
    price_vs_50 = vs(dmas[50])
    price_vs_200 = vs(dmas[200])

    gap_20_50_pct = (
        round((dmas[20] - dmas[50]) / dmas[50] * 100, 2)
        if dmas[20] is not None and dmas[50] is not None
        else None
    )

    crossover_state = "none"
    prior_gap = prior_dma.get("gap_20_50_pct")
    if gap_20_50_pct is not None and prior_gap is not None:
        if prior_gap <= 0 < gap_20_50_pct:
            crossover_state = "golden_cross"
        elif prior_gap >= 0 > gap_20_50_pct:
            crossover_state = "death_cross"

    changed = True
    if prior_dma:
        gap_same = (
            prior_gap is not None and gap_20_50_pct is not None
            and abs(gap_20_50_pct - prior_gap) < 1.0
        )
        crossover_same = crossover_state == "none"
        changed = not (gap_same and crossover_same)

    written = changed and settled
    if written:
        today = effective_trading_date(exchange=exchange).isoformat()
        db.execute(
            """INSERT OR REPLACE INTO dma_levels
               (date, close, dma_10, dma_20, dma_50, dma_100, dma_200,
                price_vs_20, price_vs_50, price_vs_200, gap_20_50_pct,
                crossover_state, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                today, close, dmas[10], dmas[20], dmas[50], dmas[100], dmas[200],
                price_vs_20, price_vs_50, price_vs_200, gap_20_50_pct,
                crossover_state, None,
            ),
        )

    return {
        "written": written,
        "result": {
            "close": close,
            "dma_10": dmas[10], "dma_20": dmas[20], "dma_50": dmas[50],
            "dma_100": dmas[100], "dma_200": dmas[200],
            "price_vs_20": price_vs_20, "price_vs_50": price_vs_50, "price_vs_200": price_vs_200,
            "gap_20_50_pct": gap_20_50_pct,
            "crossover_state": crossover_state,
        },
    }


def compute_vpoc(df: pd.DataFrame, close: float, bins: int = VPOC_BINS) -> dict:
    """
    Build a volume profile over `df` (the same cached OHLCV window already
    fetched for Wyckoff/fib/DMA -- no separate download, unlike the Elliott
    Wave heuristic it replaces) and find the VPOC: the price bucket that
    traded the most volume.

    Each day's volume is assigned entirely to the bucket containing that
    day's typical price (High+Low+Close)/3, across `bins` equal-width
    buckets spanning the period's typical-price range -- the standard
    simplified daily volume-profile construction. `poc_volume_share` (the
    winning bucket's share of total volume) doubles as a confidence proxy:
    a sharply concentrated profile is a more reliable magnet/support level
    than a flat one.

    Returns dict with vpoc_price, lookback_days, bins, poc_volume_share,
    price_vs_vpoc ('above'|'below'|'at'), distance_pct, confidence, notes.
    """
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    volume = df["Volume"]

    lo, hi = float(typical.min()), float(typical.max())
    if hi <= lo:
        return {
            "vpoc_price": None, "lookback_days": len(df), "bins": bins,
            "poc_volume_share": None, "price_vs_vpoc": None, "distance_pct": None,
            "confidence": 20, "notes": "unclear: no price range to bucket",
        }

    width = (hi - lo) / bins
    bucket_volume = [0.0] * bins
    for price, vol in zip(typical.values, volume.values):
        idx = min(int((float(price) - lo) / width), bins - 1)
        bucket_volume[idx] += float(vol)

    total_volume = sum(bucket_volume)
    poc_idx = max(range(bins), key=lambda i: bucket_volume[i])
    vpoc_price = round(lo + (poc_idx + 0.5) * width, 2)
    poc_volume_share = round(bucket_volume[poc_idx] / total_volume, 4) if total_volume else 0.0

    distance_pct = round((close - vpoc_price) / vpoc_price * 100, 2)
    if abs(distance_pct) <= 0.5:
        price_vs_vpoc = "at"
    else:
        price_vs_vpoc = "above" if close > vpoc_price else "below"

    # concentrated profile -> more reliable level; 30 floor keeps it below
    # Wyckoff's own confidence ceiling even at max concentration
    confidence = round(min(70, 30 + poc_volume_share * 200))

    return {
        "vpoc_price": vpoc_price,
        "lookback_days": len(df),
        "bins": bins,
        "poc_volume_share": poc_volume_share,
        "price_vs_vpoc": price_vs_vpoc,
        "distance_pct": distance_pct,
        "confidence": confidence,
        "notes": f"price {price_vs_vpoc} VPOC by {abs(distance_pct)}%, POC holds {poc_volume_share:.0%} of period volume",
    }


def fetch_vpoc(df: pd.DataFrame, live_quote: dict) -> dict:
    """
    Pure compute wrapper around compute_vpoc() -- no db handle, no writes.
    Uses update_run's own already-fetched df, not a fresh download.
    """
    return compute_vpoc(df, float(live_quote["close"]))


def write_vpoc(db, computed: dict, prior_vpoc: dict, exchange: str, settled: bool) -> dict:
    """
    Write vpoc_state only if the session has `settled` and vpoc_price moved
    by more than VPOC_CHANGE_THRESHOLD_PCT from the prior row -- same "only
    log what changed" discipline as fib/DMA.

    Returns {"written": bool, "result": {...}}.
    """
    changed = True
    if prior_vpoc and prior_vpoc.get("vpoc_price") and computed["vpoc_price"]:
        prior_price = prior_vpoc["vpoc_price"]
        changed = abs(computed["vpoc_price"] - prior_price) / prior_price > VPOC_CHANGE_THRESHOLD_PCT

    written = changed and settled
    if written:
        today = effective_trading_date(exchange=exchange).isoformat()
        db.execute(
            """INSERT OR REPLACE INTO vpoc_state
               (date, vpoc_price, lookback_days, bins, poc_volume_share,
                price_vs_vpoc, distance_pct, confidence, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                today, computed["vpoc_price"], computed["lookback_days"], computed["bins"],
                computed["poc_volume_share"], computed["price_vs_vpoc"], computed["distance_pct"],
                computed["confidence"], computed["notes"],
            ),
        )

    return {"written": written, "result": computed}


# Static reference table -- skill Step 6b's "Weighted inputs" table, verbatim.
# Not computed per-run: this is the fixed weight/lean reference the skill's
# manual synthesis (and confidence_signals()'s mechanical subset) is judged
# against. Keys match confidence_signals()'s signal names where a mechanical
# equivalent exists; the rest (delivery, shareholding, quarterly, sector RS,
# sector forecast, management, news) are skill-manual-step-only and have no
# confidence_signals() counterpart.
SIGNAL_WEIGHT_TABLE = {
    "delivery_vs_confluence": {
        "weight": "high",
        "bullish_lean": "delta_vs_avg_pp >=10pp at a level = strong corroboration; a rally/breakdown with delivery below the 10-day avg at the level = corroboration is missing, weigh down regardless of how clean the price move looks",
    },
    "shareholding_inst_delta": {
        "weight": "high",
        "bullish_lean": "combined FII+DII move aligned with the thesis direction, net of the macro-benchmark check (only scored when a new quarter exists this run)",
    },
    "fib_wyckoff_confluence": {
        "weight": "high",
        "bullish_lean": "close within 1% of a fib level that's also within ~1% of Wyckoff support/resistance",
    },
    "wyckoff_phase": {
        "weight": "zero",
        "bullish_lean": "none -- describes the chart and supplies support/resistance only; never raises or lowers the score. On 92 large NSE stocks, 2018-2026, neither its bullish nor its bearish read separated winners from losers (task:080aada9). Structure-Violated is still reported as a risk warning and an ALERT flag",
    },
    "quarterly_beat_miss": {
        "weight": "medium-high",
        "bullish_lean": "beat_miss aligned with thesis direction",
    },
    "sector_relative_strength": {
        "weight": "medium",
        "bullish_lean": "move is stock-specific (diverges from peers/benchmark), not sector-wide drift",
    },
    "dma_stacking": {
        "weight": "medium",
        "bullish_lean": "price vs 20/50/200DMA ordering and any confirmed crossover aligned with thesis direction",
    },
    "sector_forecast": {
        "weight": "low-medium",
        "bullish_lean": "bullish/bearish outlook aligned with thesis direction -- context, per Step 3c's own rule, never a standalone mover",
    },
    "price_extension": {
        "weight": "low-medium, always a drag when extreme",
        "bullish_lean": "near a 52w high/low warrants the standing 'avoid cyclicals near peak' caution regardless of what else lines up",
    },
    "management_flags": {
        "weight": "low, unless a fresh flag exists",
        "bullish_lean": "clean record = small positive/neutral; a fresh concrete governance flag caps the whole score regardless of technicals",
    },
    "vpoc": {
        "weight": "medium if poc_volume_share >=0.15, low otherwise; zero when the read is unclear/no lean",
        "bullish_lean": "lean is bullish when price_vs_vpoc is above/at, bearish when below -- a thin, spread-out volume profile (low poc_volume_share) is a weak magnet and should score low even when the direction lines up",
    },
    "news_sentiment": {
        "weight": "low-medium",
        "bullish_lean": "recent bullish/bearish news volume and severity aligned with thesis direction",
    },
    "fno_positioning": {
        "weight": "zero unless a fresh aggressive counter-thesis near-month futures buildup exists this run; then a drag, never a boost",
        "bullish_lean": "the near-month future's buildup_label AGAINST the thesis (short_buildup while accumulation_watch, or long_buildup while distribution_watch) on a meaningful OI + price move = the thesis is being fought, weigh the score down; a with-thesis buildup, short_covering, long_unwinding, or a PCR shift is context only and never lifts the score -- positioning is not ownership and reverses fast. Discount toward omitted during expiry week (is_expiry_day). F&O-eligible configs only (cfg['fno']); simply absent otherwise.",
    },
}


def signal_weight_table() -> dict:
    """
    Returns the skill's Step 6b "Weighted inputs" reference table as a typed
    dict: {"signals": {name: {"weight": str, "bullish_lean": str}}}. This is
    the fixed reference table (see SIGNAL_WEIGHT_TABLE), not per-run computed
    values -- for actual computed signals this run, see confidence_signals()
    (the subset it can derive mechanically) which update_run() returns.
    """
    return {"signals": SIGNAL_WEIGHT_TABLE}


def confidence_signals(price: dict, wyckoff: dict, fib: dict, dma: dict, vpoc: dict, thesis_mode: str = None) -> dict:
    """
    Deterministic half of Step 6b's composite confidence score: gathers
    every signal that update_run() itself can compute mechanically (fib x
    Wyckoff confluence, DMA stacking/crossover, VPOC price relationship,
    and 52-week price extension) into the same weighted-table shape the
    skill uses.

    Deliberately does NOT include delivery %, shareholding trend, quarterly
    beat/miss, sector forecast, or management flags -- those come from the
    skill's manual/interactive steps and are outside update_run()'s scope
    (per its own docstring). Deliberately does NOT compute a final 0-100
    score or rationale either -- Step 6b is explicit that the synthesis is
    qualitative, not a formula, so scoring stays a judgment call layered on
    top of this signal table, not something baked in here.

    Returns {"thesis_mode": ..., "score_direction": ..., "signals": {name:
    {"weight": ..., "lean": ..., "thesis_lean": ..., "note": ...}}}.
    "lean" is the raw market direction, "bullish"/"bearish". "thesis_lean"
    is that same read relative to the config's thesis_mode: "supports" or
    "against". Score with thesis_lean, not lean. For distribution_watch a
    bearish read SUPPORTS the thesis and raises the score -- the 0-100
    score always measures how well the current thesis is corroborated,
    never how bullish the stock looks. Both are None when the signal has no
    directional read this run and should be omitted from scoring, never
    averaged in as neutral; thesis_lean is also None when thesis_mode is
    unset.
    """
    signals = {}

    w_res = wyckoff.get("result", {})
    f_res = fib.get("result", {})
    d_res = dma.get("result", {})
    v_res = vpoc.get("result", {})

    # Fib x Wyckoff confluence
    close = float(price["close"])
    nearest_fib_price = f_res.get("nearest_level_price")
    wyckoff_support = w_res.get("support_level")
    wyckoff_resistance = w_res.get("resistance_level")
    confluence_note = None
    confluence_lean = None
    if nearest_fib_price is not None:
        near_fib = abs(nearest_fib_price - close) / close <= 0.01
        near_wyckoff = any(
            lvl is not None and abs(nearest_fib_price - lvl) / lvl <= 0.01
            for lvl in (wyckoff_support, wyckoff_resistance)
        )
        if near_fib and near_wyckoff:
            confluence_lean = "bullish" if (wyckoff_support and abs(nearest_fib_price - wyckoff_support) / wyckoff_support <= 0.01) else "bearish"
            confluence_note = f"close within 1% of {f_res.get('nearest_level')} fib, which is also within 1% of a Wyckoff level"
    signals["fib_wyckoff_confluence"] = {"weight": "high", "lean": confluence_lean, "note": confluence_note}

    # Wyckoff phase: no measured predictive edge, so it carries no lean (task:080aada9)
    phase = w_res.get("phase")
    signals["wyckoff_phase"] = {
        "weight": "zero",
        "lean": None,
        "note": f"phase={phase}, score={w_res.get('score')} -- description only, excluded from scoring",
    }
    if phase == "Structure-Violated":
        signals["wyckoff_phase"]["warning"] = (
            "price is below the selling-climax low; report as a downside risk, do not score it"
        )

    # DMA stacking/crossover
    dma_lean = None
    if d_res.get("price_vs_20") and d_res.get("price_vs_50") and d_res.get("price_vs_200"):
        above_count = sum(1 for k in ("price_vs_20", "price_vs_50", "price_vs_200") if d_res[k] == "above")
        if above_count == 3:
            dma_lean = "bullish"
        elif above_count == 0:
            dma_lean = "bearish"
    if d_res.get("crossover_state") == "golden_cross":
        dma_lean = "bullish"
    elif d_res.get("crossover_state") == "death_cross":
        dma_lean = "bearish"
    signals["dma_stacking"] = {
        "weight": "medium",
        "lean": dma_lean,
        "note": f"vs 20/50/200: {d_res.get('price_vs_20')}/{d_res.get('price_vs_50')}/{d_res.get('price_vs_200')}, crossover={d_res.get('crossover_state')}",
    }

    # VPOC -- weight scales with how concentrated the volume profile is;
    # a flat profile (low poc_volume_share) is a weak level, not a strong one
    poc_share = v_res.get("poc_volume_share")
    price_vs_vpoc = v_res.get("price_vs_vpoc")
    if poc_share is not None and price_vs_vpoc:
        weight = "medium" if poc_share >= 0.15 else "low"
        vpoc_lean = "bullish" if price_vs_vpoc in ("above", "at") else "bearish"
        signals["vpoc"] = {
            "weight": weight,
            "lean": vpoc_lean,
            "note": v_res.get("notes"),
        }
    else:
        signals["vpoc"] = {"weight": "zero", "lean": None, "note": "unclear -- excluded from scoring, not neutral"}

    for sig in signals.values():
        sig["thesis_lean"] = _thesis_lean(sig["lean"], thesis_mode)
    return {
        "thesis_mode": thesis_mode,
        "score_direction": SCORE_DIRECTION.get(thesis_mode),
        "signals": signals,
    }


# What a higher Step 6b score means, per thesis_mode. The score measures
# corroboration of the CURRENT thesis, so under distribution_watch bearish
# evidence pushes it up.
SCORE_DIRECTION = {
    "accumulation_watch": "higher = bullish/accumulation setup better corroborated; bullish evidence raises the score",
    "distribution_watch": "higher = distribution/breakdown read better corroborated; bearish evidence raises the score",
}


def _thesis_lean(lean: str, thesis_mode: str):
    """Map a raw bullish/bearish lean onto supports/against for thesis_mode."""
    if lean not in ("bullish", "bearish") or thesis_mode not in SCORE_DIRECTION:
        return None
    thesis_is_bullish = thesis_mode == "accumulation_watch"
    return "supports" if (lean == "bullish") == thesis_is_bullish else "against"


def _fetch_via_curl(url: str, timeout: int = 10) -> str:
    """
    Fallback fetch of `url` via the system `curl` binary, used when
    a Python request is rejected by NSE's Akamai edge. Observed 2026-09-04
    with urllib:
    urllib got a 404 on the MTO_04092026.DAT archive file while `curl` to
    the exact same URL, same day, returned 200 with the real file --
    Akamai appears to fingerprint/rate-limit urllib's request differently
    than curl's, so a urllib failure alone isn't proof the file is
    genuinely unpublished yet.

    `-f` makes curl exit non-zero on an HTTP error status (so a real
    404 -- weekend/holiday/not-yet-published -- still surfaces as a
    failure here, just via curl's exit code instead of urllib's
    HTTPError). Raises FileNotFoundError if curl isn't on PATH (an
    environment problem, not "no delivery row"), or RuntimeError with
    curl's stderr on any other curl failure.
    """
    if shutil.which("curl") is None:
        raise FileNotFoundError("curl not found on PATH -- cannot use it as a fallback")

    result = subprocess.run(
        ["curl", "-fsS", "-A", "Mozilla/5.0", "--max-time", str(timeout), url],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"curl fallback failed (exit {result.returncode}): {result.stderr.strip()}")
    return result.stdout


def _fetch_bytes_via_curl(url: str, timeout: int = 15) -> bytes:
    """
    Binary-safe sibling of `_fetch_via_curl`, for the zipped F&O bhavcopy.
    Same Akamai rationale (a Python client can be fingerprint-rejected
    where curl to the identical URL succeeds), but returns raw bytes -- `subprocess.run`
    is called without `text=True` so the zip payload isn't mangled by
    newline/locale translation. `-f` still makes a real HTTP error (404 on
    a weekend/holiday or not-yet-published file) surface as a non-zero exit.
    """
    if shutil.which("curl") is None:
        raise FileNotFoundError("curl not found on PATH -- cannot use it as a fallback")

    result = subprocess.run(
        ["curl", "-fsS", "-A", "Mozilla/5.0", "--max-time", str(timeout), url],
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"curl fallback failed (exit {result.returncode}): "
            f"{result.stderr.decode(errors='replace').strip()}"
        )
    return result.stdout


def fetch_delivery_pct(ticker: str, target_date: date = None) -> dict:
    """
    Fetch delivery % for `ticker` (an NSE `.NS` yfinance ticker) from NSE's
    daily "Security Wise Delivery Position" archive -- a plain HTTP GET,
    published after market close, no session/auth headers required (skill
    Step 2b's primary path). Raises ValueError for a BSE-only ticker (no
    `.NS` suffix) or when no row exists yet for `target_date` (holiday, file
    not published yet, or symbol mismatch) -- callers should not guess or
    backfill in that case, matching the skill's "stop and surface it" rule.

    Tries a plain http_get first; if that raises (Akamai can reject a
    Python request outright even when the file is genuinely published --
    see `_fetch_via_curl`'s docstring), retries once via `curl` before
    giving up. Still does NOT fall back to the Safari live-quote page or
    drive the Security-wise Archives UI -- those stay the skill's manual
    fallback/backfill paths (skill Step 2b) for when curl fails too.
    """
    if not ticker.endswith(".NS"):
        raise ValueError(f"'{ticker}' is not an NSE-listed ticker (no .NS suffix); no delivery archive exists for BSE-only symbols")

    symbol = ticker[: -len(".NS")]
    target_date = target_date or effective_trading_date(exchange="NSE")
    url = f"https://nsearchives.nseindia.in/archives/equities/mto/MTO_{target_date.strftime('%d%m%Y')}.DAT"

    try:
        text = http_get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"}).decode()
    except Exception:
        text = _fetch_via_curl(url)

    row = None
    for line in text.splitlines():
        fields = line.split(",")
        if len(fields) >= 7 and fields[0] == "20" and fields[2] == symbol:
            row = fields
            break

    if row is None:
        raise ValueError(f"no delivery row found for {symbol} on {target_date.isoformat()}")

    delivery_pct = float(row[-1])
    deliverable_qty = int(row[-2].replace(",", ""))
    qty_traded = int("".join(row[4:-2]).replace(",", ""))

    return {
        "date": target_date.isoformat(),
        "qty_traded": qty_traded,
        "deliverable_qty": deliverable_qty,
        "delivery_pct": delivery_pct,
    }


def update_delivery(db, ticker: str) -> dict:
    """
    Write today's delivery_data row from the NSE MTO archive (skill Step
    2b's primary path only -- fetch_delivery_pct() above). Unlike Wyckoff/
    fib/dma/vpoc, this writes every run rather than only on
    meaningful change: it's one new daily data point, not a recomputed
    state, so there's no no-op write to avoid.

    The trailing average is the mean of the last (up to) 10 rows strictly
    OLDER than the session being written, so re-fetching a session never
    counts its own row. With no older row, avg_10d_delivery_pct is None
    rather than a fabricated baseline.

    Returns {"written": bool, "result": {...}} on success, or
    {"written": False, "result": {"error": ...}} if the archive fetch
    failed (no row published yet, non-NSE ticker, network error) -- the
    skill's Safari live-quote fallback and Security-wise Archives backfill
    UI remain the manual paths for those cases, not handled here.
    """
    try:
        quote = fetch_delivery_pct(ticker)
    except Exception as e:
        return {"written": False, "result": {"error": str(e)}}

    prior = [
        r[0] for r in db.execute(
            "SELECT delivery_pct FROM delivery_data WHERE date < ? AND delivery_pct IS NOT NULL "
            "ORDER BY date DESC LIMIT 10",
            (quote["date"],),
        ).fetchall()
    ]
    avg_10d = round(sum(prior) / len(prior), 2) if prior else None
    delta_vs_avg = round(quote["delivery_pct"] - avg_10d, 2) if avg_10d is not None else None

    db.execute(
        """INSERT OR REPLACE INTO delivery_data
           (date, qty_traded, deliverable_qty, delivery_pct, avg_10d_delivery_pct, delta_vs_avg_pp, notes)
           VALUES (:date, :qty_traded, :deliverable_qty, :delivery_pct, :avg_10d, :delta_vs_avg, NULL)""",
        {**quote, "avg_10d": avg_10d, "delta_vs_avg": delta_vs_avg},
    )

    return {
        "written": True,
        "result": {**quote, "avg_10d_delivery_pct": avg_10d, "delta_vs_avg_pp": delta_vs_avg},
    }


# --- FINRA Reg SHO daily short-sale volume (US-listed configs; short_volume table) ---

FINRA_API_URL = "https://api.finra.org/data/group/otcMarket/name/regShoDaily"

# Single-date fallback only: cdn.finra.org sits behind Cloudflare bot
# management and started returning 403 AccessDenied for every key after a
# ~40-request per-date burst (observed 2026-09-15), while the Query API kept
# serving the same data -- so the API is primary and backfills are one range
# request, never a per-date loop against the CDN.
FINRA_SHORT_VOLUME_URL = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{yyyymmdd}.txt"

FINRA_API_PAGE_LIMIT = 5000

US_EXCHANGES = ("NYSE", "NASDAQ")

SHORT_VOLUME_BASELINE_ROWS = 10  # avg_10d_short_pct stays NULL until this many prior rows exist


def finra_symbol(ticker: str) -> str:
    """yfinance ticker -> FINRA CNMS symbol (class shares: BRK-B -> BRK.B)."""
    return ticker.upper().replace("-", ".")


def parse_finra_short_volume(text: str, symbol: str) -> dict:
    """
    Pull `symbol`'s row out of a FINRA consolidated-NMS daily short-sale
    volume file (pipe-delimited: Date|Symbol|ShortVolume|ShortExemptVolume|
    TotalVolume|Market). Volumes are fractional in the file (fractional-share
    trades) and rounded to whole shares here. Raises ValueError if the symbol
    has no row.
    """
    for line in text.splitlines():
        fields = line.strip().split("|")
        if len(fields) >= 6 and fields[1] == symbol:
            short, exempt, total = float(fields[2]), float(fields[3]), float(fields[4])
            return {
                "date": datetime.strptime(fields[0], "%Y%m%d").date().isoformat(),
                "short_volume": round(short),
                "short_exempt_volume": round(exempt),
                "finra_total_volume": round(total),
                "short_pct": round(100 * short / total, 1) if total else None,
                "markets": fields[5],
            }
    raise ValueError(f"no FINRA short-volume row for {symbol}")


def aggregate_finra_api_rows(rows: list) -> dict:
    """
    Sum FINRA Query API regShoDaily rows (one per reporting facility --
    B = NASDAQ Chicago TRF, Q = NASDAQ Carteret TRF, N = NYSE TRF) into one
    consolidated row per tradeReportDate, the same totals as the CDN's
    CNMSshvol file. Returns {iso_date: row} in parse_finra_short_volume's
    shape.
    """
    agg = {}
    for r in rows:
        a = agg.setdefault(r["tradeReportDate"], {"short": 0.0, "exempt": 0.0, "total": 0.0, "markets": set()})
        a["short"] += r.get("shortParQuantity") or 0
        a["exempt"] += r.get("shortExemptParQuantity") or 0
        a["total"] += r.get("totalParQuantity") or 0
        if r.get("marketCode"):
            a["markets"].add(r["marketCode"])
    return {
        d: {
            "date": d,
            "short_volume": round(a["short"]),
            "short_exempt_volume": round(a["exempt"]),
            "finra_total_volume": round(a["total"]),
            "short_pct": round(100 * a["short"] / a["total"], 1) if a["total"] else None,
            "markets": ",".join(sorted(a["markets"])),
        }
        for d, a in agg.items()
    }


def _finra_api_post(body: dict) -> list:
    """POST one regShoDaily query; http_post first, one `curl` retry on failure."""
    payload = json.dumps(body)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    try:
        return json.loads(http_post(FINRA_API_URL, content=payload.encode(), headers=headers, timeout=20))
    except Exception:
        if shutil.which("curl") is None:
            raise
        result = subprocess.run(
            ["curl", "-fsS", "--max-time", "30", "-X", "POST",
             "-H", "Content-Type: application/json", "-H", "Accept: application/json",
             "-d", payload, FINRA_API_URL],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"FINRA API curl fallback failed (exit {result.returncode}): {result.stderr.strip()}")
        return json.loads(result.stdout or "[]")


def fetch_finra_short_volume_range(ticker: str, start: date, end: date) -> dict:
    """
    One FINRA Query API request (paged) for `ticker`'s short-sale volume over
    [start, end] inclusive -> {iso_date: consolidated row}. Dates with no
    published data (weekend/holiday/not yet published) are simply absent.
    """
    rows, offset = [], 0
    while True:
        page = _finra_api_post({
            "limit": FINRA_API_PAGE_LIMIT,
            "offset": offset,
            "compareFilters": [{
                "compareType": "EQUAL",
                "fieldName": "securitiesInformationProcessorSymbolIdentifier",
                "fieldValue": finra_symbol(ticker),
            }],
            "dateRangeFilters": [{
                "fieldName": "tradeReportDate",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
            }],
        })
        rows.extend(page)
        if len(page) < FINRA_API_PAGE_LIMIT:
            break
        offset += FINRA_API_PAGE_LIMIT
    return aggregate_finra_api_rows(rows)


def _fetch_finra_cdn_text(target_date: date) -> str:
    url = FINRA_SHORT_VOLUME_URL.format(yyyymmdd=target_date.strftime("%Y%m%d"))
    try:
        return http_get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"}).decode()
    except Exception:
        return _fetch_via_curl(url, timeout=20)


def fetch_finra_short_volume(ticker: str, target_date: date) -> dict:
    """
    Fetch `ticker`'s consolidated FINRA Reg SHO short-sale volume for
    `target_date`. Query API first; if it errors or has no row for the date,
    one fallback to the CDN daily file (see FINRA_SHORT_VOLUME_URL's comment
    for why the CDN is not primary). Data publishes the evening of the
    session (~6 PM ET); a date with no data from either source raises --
    callers do not guess a value.
    """
    api_error = None
    try:
        row = fetch_finra_short_volume_range(ticker, target_date, target_date).get(target_date.isoformat())
        if row is not None:
            return row
    except Exception as e:
        api_error = e

    try:
        row = parse_finra_short_volume(_fetch_finra_cdn_text(target_date), finra_symbol(ticker))
    except Exception as e:
        raise ValueError(
            f"no FINRA short-volume data for {finra_symbol(ticker)} on {target_date.isoformat()} "
            f"(API: {api_error or 'no row'}; CDN: {e})"
        )
    if row["date"] != target_date.isoformat():
        raise ValueError(f"FINRA file for {target_date.isoformat()} carried date {row['date']}")
    return row


def write_short_volume(db, row: dict, consolidated_volume) -> dict:
    """
    Write one short_volume row. Writes every time (a daily data point, like
    delivery_data). The trailing baseline is taken from rows strictly OLDER
    than `row["date"]`, so a backfill written oldest-first gets a correct
    point-in-time average, and it stays NULL until SHORT_VOLUME_BASELINE_ROWS
    prior rows exist (never a fabricated baseline). `consolidated_volume`
    (all-venue volume for the session) may be None, leaving
    finra_share_pct NULL.
    """
    prior = [
        r[0] for r in db.execute(
            "SELECT short_pct FROM short_volume WHERE date < ? AND short_pct IS NOT NULL "
            "ORDER BY date DESC LIMIT ?",
            (row["date"], SHORT_VOLUME_BASELINE_ROWS),
        ).fetchall()
    ]
    avg = (
        round(sum(prior) / len(prior), 1)
        if len(prior) >= SHORT_VOLUME_BASELINE_ROWS else None
    )
    delta = round(row["short_pct"] - avg, 1) if avg is not None and row["short_pct"] is not None else None
    finra_share = (
        round(100 * row["finra_total_volume"] / consolidated_volume, 1)
        if consolidated_volume else None
    )
    result = {
        **row,
        "consolidated_volume": int(consolidated_volume) if consolidated_volume else None,
        "finra_share_pct": finra_share,
        "avg_10d_short_pct": avg,
        "delta_vs_avg_pp": delta,
    }
    db.execute(
        """INSERT OR REPLACE INTO short_volume
           (date, short_volume, short_exempt_volume, finra_total_volume, consolidated_volume,
            short_pct, finra_share_pct, avg_10d_short_pct, delta_vs_avg_pp, markets, notes)
           VALUES (:date, :short_volume, :short_exempt_volume, :finra_total_volume, :consolidated_volume,
                   :short_pct, :finra_share_pct, :avg_10d_short_pct, :delta_vs_avg_pp, :markets, NULL)""",
        result,
    )
    return {"written": True, "result": result}


def update_short_volume(db, ticker: str, exchange: str, target_date: date = None) -> dict:
    """
    Daily path: write the short_volume row for the last completed US session
    (effective_trading_date, so an IST-morning run lands on the prior US
    close). Consolidated volume comes from that date's price_history row if
    update_price already wrote it (None otherwise). Returns
    {"written": False, "result": {"error": ...}} on a fetch failure -- during
    the live US session the day's file doesn't exist yet, which is expected.
    """
    target_date = target_date or effective_trading_date(exchange=exchange)
    try:
        row = fetch_finra_short_volume(ticker, target_date)
    except Exception as e:
        return {"written": False, "result": {"error": str(e), "date": target_date.isoformat()}}
    vol = db.execute(
        "SELECT volume FROM price_history WHERE date = ?", (row["date"],)
    ).fetchone()
    return write_short_volume(db, row, vol[0] if vol else None)


def backfill_short_volume(db, ticker: str, exchange: str, sessions: int) -> dict:
    """
    Backfill the last `sessions` completed sessions, oldest-first (so each
    row's trailing baseline is point-in-time correct). Session dates and
    consolidated volume come from yfinance daily bars -- price_history is
    NOT touched (it only takes settled closes via update_price). A session
    still in progress is excluded. One Query API range request covers every
    date (never a per-date CDN loop); sessions with no row are collected as
    errors, not raised.
    """
    last_done = effective_trading_datetime(exchange=exchange)
    last_done_date = last_done.date() if last_done.time() >= market_close(exchange) else None
    hist = yf.Ticker(ticker).history(period="3mo", interval="1d", auto_adjust=False)
    bars = [
        (idx.date(), int(v)) for idx, v in hist["Volume"].items()
        if last_done_date is None and idx.date() < last_done.date()
        or last_done_date is not None and idx.date() <= last_done_date
    ][-sessions:]

    if not bars:
        return {"written": 0, "rows": [], "errors": [{"error": "no completed sessions in yfinance history"}]}
    data = fetch_finra_short_volume_range(ticker, bars[0][0], bars[-1][0])

    written, errors = [], []
    for d, vol in bars:
        row = data.get(d.isoformat())
        if row is None:
            errors.append({"date": d.isoformat(), "error": "no FINRA API row for this session"})
            continue
        written.append(write_short_volume(db, row, vol)["result"])
    return {"written": len(written), "rows": written, "errors": errors}


# --- F&O near-month positioning (skill Step 2c; F&O-eligible configs only) ---

_FNO_BUILDUP_DEADBAND_PCT = 0.1  # |move| below this on either axis => "flat", not a directional buildup


def nse_fno_symbol(cfg: dict) -> str:
    """
    The NSE trading symbol to look up in the F&O bhavcopy, parsed from the
    config's existing `nse_url` (`...?symbol=<SYM>`) rather than stored as a
    duplicate field. Raises ValueError for a non-NSE config or an
    `nse_url` with no parseable `symbol=` -- the F&O signal has no meaning
    for a BSE-only listing and the caller should surface that, not guess
    from the yfinance ticker.
    """
    if cfg.get("exchange") != "NSE":
        raise ValueError(f"F&O signal is NSE-only; config exchange is {cfg.get('exchange')!r}")
    m = re.search(r"[?&]symbol=([A-Za-z0-9&_-]+)", cfg.get("nse_url", "") or "")
    if not m:
        raise ValueError("cannot parse an NSE symbol from cfg['nse_url'] for the F&O lookup")
    return m.group(1).upper()


def _classify_buildup(price_chg_pct, oi_chg_pct) -> str:
    """price-move sign x OI-change sign on the near-month future -> the
    standard 4-way F&O positioning taxonomy, with a flat deadband so a
    near-zero move on either axis isn't over-read as a directional signal."""
    if (
        price_chg_pct is None
        or oi_chg_pct is None
        or abs(price_chg_pct) < _FNO_BUILDUP_DEADBAND_PCT
        or abs(oi_chg_pct) < _FNO_BUILDUP_DEADBAND_PCT
    ):
        return "flat"
    if oi_chg_pct > 0:
        return "long_buildup" if price_chg_pct > 0 else "short_buildup"
    return "short_covering" if price_chg_pct > 0 else "long_unwinding"


def fetch_fno_oi(symbol: str, target_date: date = None) -> dict:
    """
    Near-month F&O positioning for an NSE F&O symbol from the daily UDiFF
    F&O bhavcopy (`nsearchives.nseindia.in/content/fo/
    BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip`) -- a plain HTTP GET of
    a zip, published post-close, no session/auth (skill Step 2c's primary
    path). http_get first, then `curl` once on failure (same Akamai rationale
    as delivery %; see `_fetch_bytes_via_curl`). Raises ValueError when the
    file has no stock-futures (`STF`) row for `symbol` -- i.e. it isn't an
    F&O-listed name, or (holiday/not-published-yet) the file itself is
    absent, surfaced as a fetch exception. Does NOT backfill or fall back to
    a live option-chain scrape -- "stop and surface it", same as delivery %.

    Only the post-Jul-2024 UDiFF format is handled. `target_date` merely
    DEFAULTS to the effective trading day, so a historical fetch is a caller
    convention the tracker keeps, not a capability limit here -- the archive
    itself is deep (a cookieless GET of the 2025-01-02 file returns 200).
    The legacy `fo<DDMMYYYY>bhav.csv` layout is still unreachable, and the
    backfill path that exists (`stock_tracker/utils/bhavcopy_backfill.py`)
    deliberately does not go through this function -- see the gotcha below.

    "Near-month" = the earliest expiry among the symbol's STF rows. PCR is
    OI-based, summed over that same near-month expiry's option strikes.

    EXPIRY-DAY GOTCHA. `min(XpryDt)` is the right contract on every session
    except one: on expiry day it is the contract settling within hours. That
    contract converges mechanically to cash, so its price move and its OI
    collapse are settlement arithmetic, not positioning -- the returned
    `buildup_label` is wrong in kind that day, not merely noisy.

    This is a KNOWN, deliberate divergence from the other reader of the same
    bhavcopy: `graph_metrics.load_bhavcopy()` takes the nearest expiry
    STRICTLY AFTER TradDt and so never reports a settling contract (fixed in
    ef89274). On 2026-09-29 the two disagreed by construction -- NIFTY 09-29
    basis -28.4 (converging) vs 10-27 +149.5 (actual positioning).

    Not fixed here because Step 2c is drag-only and judgment-gated: the skill
    discounts the label on `is_expiry: True` (docs/methodology/20-signals.md,
    "Expiry-DAY gotcha"), whereas the graph store calibrates thresholds
    against a cross-session series and could not tolerate one mechanical
    outlier per month. Callers that need a positional near-month on an expiry
    day should read the store's `*_near_month_*` metrics instead.
    """
    target_date = target_date or effective_trading_date(exchange="NSE")
    url = (
        "https://nsearchives.nseindia.in/content/fo/"
        f"BhavCopy_NSE_FO_0_0_0_{target_date.strftime('%Y%m%d')}_F_0000.csv.zip"
    )

    try:
        raw = http_get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    except Exception:
        raw = _fetch_bytes_via_curl(url)

    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        csv_name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        rows = list(csv.DictReader(io.TextIOWrapper(zf.open(csv_name), encoding="utf-8")))

    mine = [r for r in rows if r.get("TckrSymb") == symbol]
    futs = [r for r in mine if r.get("FinInstrmTp") == "STF"]
    if not futs:
        raise ValueError(
            f"no stock-futures (STF) rows for {symbol} in the {target_date.isoformat()} "
            f"F&O bhavcopy -- not an F&O-listed symbol (or the file isn't published yet)"
        )

    near_expiry = min(r["XpryDt"] for r in futs)
    near_fut = next(r for r in futs if r["XpryDt"] == near_expiry)

    fut_oi = int(float(near_fut["OpnIntrst"]))
    oi_chg = int(float(near_fut["ChngInOpnIntrst"]))
    prev_oi = fut_oi - oi_chg
    fut_oi_chg_pct = round(100.0 * oi_chg / prev_oi, 2) if prev_oi > 0 else None

    fut_close = float(near_fut["ClsPric"])
    fut_prev_close = float(near_fut["PrvsClsgPric"])
    price_chg_pct = (
        round(100.0 * (fut_close - fut_prev_close) / fut_prev_close, 2)
        if fut_prev_close > 0
        else None
    )

    opts = [r for r in mine if r.get("FinInstrmTp") == "STO" and r["XpryDt"] == near_expiry]
    ce_oi = sum(int(float(r["OpnIntrst"])) for r in opts if r.get("OptnTp") == "CE")
    pe_oi = sum(int(float(r["OpnIntrst"])) for r in opts if r.get("OptnTp") == "PE")
    pcr_oi = round(pe_oi / ce_oi, 3) if ce_oi > 0 else None

    return {
        "date": target_date.isoformat(),
        "near_expiry": near_expiry,
        "fut_oi": fut_oi,
        "fut_oi_chg_pct": fut_oi_chg_pct,
        "fut_close": round(fut_close, 2),
        "price_chg_pct": price_chg_pct,
        "buildup_label": _classify_buildup(price_chg_pct, fut_oi_chg_pct),
        "pcr_oi": pcr_oi,
    }


def update_fno(db, symbol: str, prior_fno_rows: list) -> dict:
    """
    Write today's fno_data row from the F&O bhavcopy (skill Step 2c's
    primary path -- fetch_fno_oi() above). Writes every run, not only on
    change: one new daily data point like delivery_data, not a recomputed
    state.

    `prior_fno_rows` is the last (up to a few) stored `pcr_oi` values,
    most-recent-first -- only [0] is used, as `pcr_prev`, so the trend
    (PCR rising = more put OI = ...) is visible from the row alone. Pass
    `[]` for a new config (`pcr_prev` comes back None, not fabricated).

    Returns {"written": bool, "result": {...}} -- on a fetch failure
    (weekend/holiday/not-published, or `symbol` not F&O-listed) returns
    {"written": False, "result": {"error": ...}}; the skill does not
    backfill this, it just notes the signal was unavailable that run.

    This is a STANDALONE step -- update_run() never calls it (unlike
    update_delivery). The skill invokes the `update_fno` MCP tool directly
    at Step 2c, and only when `cfg["fno"]` is true.
    """
    try:
        quote = fetch_fno_oi(symbol)
    except Exception as e:
        return {"written": False, "result": {"error": str(e)}}

    pcr_prev = prior_fno_rows[0] if prior_fno_rows else None

    db.execute(
        """INSERT OR REPLACE INTO fno_data
           (date, near_expiry, fut_oi, fut_oi_chg_pct, fut_close, price_chg_pct,
            buildup_label, pcr_oi, pcr_prev, notes)
           VALUES (:date, :near_expiry, :fut_oi, :fut_oi_chg_pct, :fut_close, :price_chg_pct,
                   :buildup_label, :pcr_oi, :pcr_prev, NULL)""",
        {**quote, "pcr_prev": pcr_prev},
    )

    return {"written": True, "result": {**quote, "pcr_prev": pcr_prev}}


MIN_WEEKLY_BARS = 13  # the 3mo window reads iloc[-13]; fewer bars can't give a real return


def _align_weekly_closes(raw: pd.DataFrame, tickers: list[str]) -> tuple[pd.DataFrame, dict]:
    """Put every ticker's weekly closes on one W-FRI grid, drop sparse ones, drop incomplete rows.

    Two yfinance quirks this guards against, both of which used to end in a
    bogus "stale/incorrect ticker" error or, worse, a silent 0.0% return:
    - an NSE stock's weekly bar is dated on the Monday of its week but an
      index's on the Friday, so a plain dropna() over the joint frame finds
      no shared row. Resampling each column to Friday-ending weeks (last valid
      close in the week) puts both on the same label.
    - an index can come back with a single bar in the whole window
      (^CNXAUTO does); left in, it collapses the joint frame to one row and
      every return reads 0.0. A non-primary ticker with fewer than
      MIN_WEEKLY_BARS bars is dropped and reported in the second return value
      ({ticker: bars_returned}) instead of poisoning the others.

    tickers[0] is the tracked stock: with no usable history it is an error,
    never silently dropped.
    """
    has_data = raw.dropna(axis=1, how="all")
    weekly = has_data.resample("W-FRI").last()
    bars = {t: int(weekly[t].notna().sum()) if t in weekly else 0 for t in tickers}
    unavailable = {t: n for t, n in bars.items() if n < MIN_WEEKLY_BARS}
    if tickers[0] in unavailable:
        raise ValueError(
            f"{tickers[0]} returned {unavailable[tickers[0]]} weekly bars "
            f"(need >= {MIN_WEEKLY_BARS}) -- check for a stale/incorrect ticker"
        )
    keep = [t for t in tickers if t not in unavailable]
    aligned = weekly[keep].dropna()
    if len(aligned) < MIN_WEEKLY_BARS:
        raise ValueError(f"no overlapping weekly price history across {keep}")
    return aligned, unavailable


def sector_relative_strength(cfg: dict) -> dict:
    """
    Sector/cap-tier relative-strength calc (skill Step 3b): 6-month and
    3-month % change for the tracked ticker, its sector peers, the sector
    benchmark index, and (if set) the cap-tier benchmark index -- via a
    single yf.download() batch call, no browsing. Read-only context, same
    as the skill's own treatment of this step: it does not get a DB table
    or its own ALERT/WATCH rule, it calibrates how much weight the
    Wyckoff/fib/delivery signals deserve.

    Returns {"skipped": True} if cfg has no `sector` block. Does NOT verify
    ticker availability for a brand-new config's candidate benchmark/peer
    tickers -- that ad hoc yfinance probing stays a manual/interactive step
    when adding a new sector block, per the skill.
    """
    sector = cfg.get("sector")
    if not sector:
        return {"skipped": True}

    tickers = [cfg["yf_ticker"]] + list(sector.get("peer_tickers", []))
    if sector.get("benchmark_ticker"):
        tickers.append(sector["benchmark_ticker"])
    if sector.get("cap_tier_benchmark_ticker"):
        tickers.append(sector["cap_tier_benchmark_ticker"])

    raw = yf.download(tickers, period="6mo", interval="1wk", progress=False, auto_adjust=True)["Close"]
    df, unavailable = _align_weekly_closes(raw, tickers)

    pct_6mo = ((df.iloc[-1] / df.iloc[0]) - 1) * 100
    pct_3mo = ((df.iloc[-1] / df.iloc[-13]) - 1) * 100 if len(df) > 13 else None

    return {
        "skipped": False,
        "tickers": [t for t in tickers if t not in unavailable],
        "unavailable": unavailable,
        "pct_6mo": {t: round(float(v), 1) for t, v in pct_6mo.items()},
        "pct_3mo": ({t: round(float(v), 1) for t, v in pct_3mo.items()} if pct_3mo is not None else None),
    }


def compute_weekly_signal(
    df: pd.DataFrame, watch_level: float = None, *, exchange: str, now: datetime = None
) -> dict:
    """Resample daily OHLCV to Friday-ending weekly bars and return the most
    recently *completed* week's close/volume plus its trailing 20-week avg
    volume -- the inputs diff_and_flag()'s weekly-close level check needs.
    "Completed" means `exchange` has no session left in the week as of `now`
    (trading_date.week_is_complete), so a mid-week or intraday-Friday run
    doesn't flag on a partial week, and a Friday-holiday week counts once
    Thursday closes. Returns {} if there isn't enough history (20 weeks to
    average + 1 completed week to check).

    With a `watch_level`, also returns `weeks_below_watch`: how many
    *consecutive* completed weeks, counting back from the latest, closed
    below it. This is the state the check actually needs -- without it every
    run re-reports an ongoing breach as a fresh "first warning" (what
    happened to thangamayl, where four consecutive sub-level weekly closes
    were each logged as the first).
    """
    weekly_close = df["Close"].resample("W-FRI").last()
    weekly_volume = df["Volume"].resample("W-FRI").sum()

    latest_complete = week_is_complete(weekly_close.index[-1].date(), now, exchange=exchange)
    idx = -1 if latest_complete else -2
    if len(weekly_close) < abs(idx) + 20:
        return {}

    avg_20w = weekly_volume.iloc[idx - 20:idx].mean()
    out = {
        "weekly_close": float(weekly_close.iloc[idx]),
        "weekly_volume": float(weekly_volume.iloc[idx]),
        "weekly_avg_volume_20w": float(avg_20w),
    }
    if watch_level is not None:
        completed = weekly_close.iloc[: idx + 1] if idx < -1 else weekly_close
        weeks_below = 0
        for close in completed.iloc[::-1]:
            if pd.isna(close) or close >= watch_level:
                break
            weeks_below += 1
        out["weeks_below_watch"] = weeks_below
    return out


def diff_and_flag(
    *,
    price: dict = None,
    prior_price: dict = None,
    wyckoff: dict = None,
    prior_wyckoff: dict = None,
    fib: dict = None,
    dma: dict = None,
    prior_dma: dict = None,
    delivery: dict = None,
    thesis_mode: str = None,
    watch_level: float = None,
    weekly_close: float = None,
    weekly_volume: float = None,
    weekly_avg_volume_20w: float = None,
    weeks_below_watch: int = None,
) -> dict:
    """
    Skill Step 6's diff/flag table, mechanized: takes this run's already-
    computed values (the shapes update_price/update_wyckoff/update_fib/
    update_dma/update_delivery return) plus the prior-state row, and
    returns the ALERT/WATCH list those inputs trigger. Pure DB-state
    comparison -- no external fetch, no browsing.

    Every parameter is optional and independently omittable; a flag whose
    inputs weren't passed is simply not evaluated (never guessed). Does NOT
    cover the flag rows that need external/manual data this function has
    no access to: new-news classification, promoter %/quarterly/analyst/
    sector-forecast deltas (Step 5/5b/3c, quarterly-cadence manual steps),
    or the macro-benchmark FII/DII rotation check (Step 5) -- those stay
    the skill's manual synthesis in Step 6/6b.

    Returns {"flags": [{"level": "ALERT"|"WATCH", "reason": str}, ...]}.
    """
    flags = []

    def alert(reason):
        flags.append({"level": "ALERT", "reason": reason})

    def watch(reason):
        flags.append({"level": "WATCH", "reason": reason})

    # Price move
    if price and prior_price and prior_price.get("close"):
        pct = (price["close"] - prior_price["close"]) / prior_price["close"] * 100
        if abs(pct) > 3:
            alert(f"Price moved {pct:+.1f}% day-over-day")

    # Wyckoff phase
    w_res = (wyckoff or {}).get("result", {})
    if w_res and prior_wyckoff:
        if w_res.get("phase") != prior_wyckoff.get("phase"):
            alert(f"Wyckoff phase changed: {prior_wyckoff.get('phase')} -> {w_res.get('phase')}")
        if w_res.get("phase") == "Structure-Violated":
            alert("Wyckoff phase is Structure-Violated")
        if w_res.get("phase") in ("Distribution-D", "Distribution-E"):
            alert(f"Wyckoff distribution verdict is live: {w_res.get('phase')}")

    # Mode-specific Wyckoff notes
    if thesis_mode == "accumulation_watch" and w_res.get("notes"):
        notes = w_res["notes"]
        # Each "; " part leads with its event name; matching substrings also
        # hit the empty-case text "No Spring/SOS/BUEC yet".
        if any(part.split(" ", 1)[0] in ("Spring", "SOS", "UTAD", "SOW") for part in notes.split("; ")):
            alert(f"Wyckoff notes contain a key event: {notes}")
        if w_res.get("phase") == "Accumulation-C-Unconfirmed":
            watch("Phase is Accumulation-C-Unconfirmed (possible spring, unrecovered)")

    # Fib confluence / swing reset
    f_res = (fib or {}).get("result", {})
    if f_res:
        distance_pct = f_res.get("distance_pct")
        wyckoff_support = w_res.get("support_level")
        wyckoff_resistance = w_res.get("resistance_level")
        nearest_price = f_res.get("nearest_level_price")
        if distance_pct is not None and distance_pct <= 1:
            near_wyckoff = nearest_price is not None and any(
                lvl is not None and abs(nearest_price - lvl) / lvl <= 0.01
                for lvl in (wyckoff_support, wyckoff_resistance)
            )
            if near_wyckoff:
                alert(f"Close within 1% of {f_res.get('nearest_level')} fib, confluent with Wyckoff level")
            else:
                watch(f"Close within 1% of {f_res.get('nearest_level')} fib, no Wyckoff confluence")
        if fib.get("swing_reset"):
            watch("Swing high/low reset -- fib levels recalculated")

    # DMA crossover / gap
    d_res = (dma or {}).get("result", {})
    if d_res:
        crossover = d_res.get("crossover_state")
        if crossover in ("golden_cross", "death_cross"):
            alert(f"DMA {crossover.replace('_', ' ')} (20/50)")
        elif prior_dma and d_res.get("gap_20_50_pct") is not None and prior_dma.get("gap_20_50_pct") is not None:
            prior_gap, gap = prior_dma["gap_20_50_pct"], d_res["gap_20_50_pct"]
            if abs(gap) < abs(prior_gap) and abs(gap - prior_gap) >= 1.0:
                watch(f"20/50 gap narrowing toward zero ({prior_gap:+.1f}% -> {gap:+.1f}%) -- approaching a cross")

    # Delivery corroboration
    if delivery:
        delta = delivery.get("delta_vs_avg_pp")
        near_level = f_res.get("distance_pct") is not None and f_res["distance_pct"] <= 1
        if delta is not None:
            if delta >= 10 and near_level:
                alert(f"Delivery % {delta:+.1f}pp above 10d avg at a Wyckoff/fib level -- corroborated demand")
            elif delta < 0 and near_level:
                watch("Price near a Wyckoff/fib level on delivery % below 10d avg -- unconfirmed move")

    # watch_level breach check. Volume is deliberately NOT a gate here: a
    # markdown out of distribution typically runs on CONTRACTING volume
    # (supply is already absorbed, no bid left to generate turnover), so
    # requiring volume > 2x the 20-week average to "confirm" a break made
    # the flag fire least often exactly when the thesis was most right.
    # Confirmation is now persistence -- two consecutive weekly closes below
    # the level -- and volume is reported alongside as evidence of what kind
    # of break it is.
    if watch_level is not None:
        vol_note = ""
        if weekly_volume is not None and weekly_avg_volume_20w:
            ratio = weekly_volume / weekly_avg_volume_20w
            kind = "expanding -- capitulation/climax character" if ratio >= 1.5 else (
                "contracting -- orderly bleed, no bid" if ratio <= 0.8 else "unremarkable")
            vol_note = f" [weekly volume {ratio:.2f}x 20wk avg, {kind}]"
        if weekly_close is not None and weekly_close < watch_level:
            if weeks_below_watch and weeks_below_watch >= 2:
                alert(
                    f"{weeks_below_watch} consecutive weekly closes below watch_level "
                    f"({weekly_close:.2f} vs {watch_level:.2f}) -- level breached and held, "
                    f"invalidation condition met{vol_note}"
                )
            else:
                watch(
                    f"First weekly close below watch_level ({weekly_close:.2f} vs "
                    f"{watch_level:.2f}) -- a second consecutive one confirms{vol_note}"
                )
        elif price and price.get("close") is not None and price["close"] < watch_level:
            watch("Daily close below watch_level -- first warning, not yet a weekly close")

    return {"flags": flags}


def _patch_nan_last_bar(df, price: dict):
    """If the cached history's bar for `price["date"]` has a NaN close (yfinance
    not yet ingested), fill its OHLCV from the settled `price` row so DMA/fib/
    VPOC aren't computed off NaN."""
    ts = [i for i in df.index if str(i.date()) == price["date"]]
    if not ts or not math.isnan(float(df.loc[ts[0], "Close"])):
        return df
    df = df.copy()
    for col, key in (("Open", "open"), ("High", "high"), ("Low", "low"), ("Close", "close"), ("Volume", "volume")):
        df.loc[ts[0], col] = price[key]
    return df


def _history_with_quote(ticker: str, period: str, price: dict, exchange: str):
    """OHLCV history that agrees with `price`. The analyzer's cache is served for
    up to a day, so it can predate the quoted session (VSXY 2026-12-04: bars
    stopped at 12-03 and a false weekly close below watch_level was flagged) or
    hold that session's half-formed bar. Either way, re-download; if yfinance
    still has no bar that new, append the quote itself.

    A half-formed bar's close can match the settled one while its volume, high
    and low are partial (ANT 2026-12-28), so once the session has settled a cache
    fetched before the close is re-downloaded whatever its close says."""
    def agrees(df):
        closes = df.loc[df.index.strftime("%Y-%m-%d") == price["date"], "Close"]
        if closes.empty:
            return False
        close = float(closes.iloc[-1])
        # NaN is _patch_nan_last_bar's case, not staleness
        return math.isnan(close) or math.isclose(close, price["close"], rel_tol=0.005)

    max_age = CACHE_MAX_AGE_DAYS
    if price["written_to_price_history"]:
        closed_at = effective_trading_datetime(exchange=exchange)
        since_close = datetime.now(closed_at.tzinfo) - closed_at
        max_age = min(max_age, since_close / timedelta(days=1))
    df = fetch_data(ticker, period=period, max_age_days=max_age)
    if agrees(df):
        return df
    df = fetch_data(ticker, period=period, refresh=True)
    day = pd.Timestamp(price["date"])
    if day > df.index[-1]:
        df = df.copy()
        df.loc[day] = {c: price[c.lower()] for c in ("Open", "High", "Low", "Close", "Volume")}
    return df


def update_run(slug: str) -> dict:
    """
    Run the mechanical (deterministic) part of a /stock-tracker pass: price,
    Wyckoff, and fib. Delivery %, news, sector RS, and checkpoint narrative
    are intentionally NOT handled here -- those stay manual/interactive.
    """
    cfg = load_config(slug)
    db = init_db(cfg["db_path"])
    prior = read_prior_state(db)

    ticker = cfg["yf_ticker"]
    period = cfg.get("wyckoff_period", "1y")
    exchange = cfg["exchange"]

    price = update_price(db, ticker, exchange)
    # Mid-session the derived values are still returned, but a row built on an
    # unfinished bar would become the next run's prior state.
    settled = price["written_to_price_history"]
    if _ohlc_missing(price):
        # No usable settled bar: fib/DMA/VPOC/short-volume would be computed
        # from a NaN close and write NaN-distance / partial-volume rows.
        db.commit()
        db.close()
        return {
            "status": "price_unavailable",
            "slug": slug,
            "price": price,
            "warning": price.get("warning")
            or "OHLC is NaN; nothing written. Re-run once the session's bar is published.",
        }
    # before fetch_wyckoff: it reads the same cache this refreshes
    df = _history_with_quote(ticker, period, price, exchange)
    df = _patch_nan_last_bar(df, price)
    computed = fetch_wyckoff(ticker, period)
    wyckoff = write_wyckoff(db, computed, prior.get("prior_wyckoff", {}), exchange, settled)
    if computed.get("as_of") and computed["as_of"] < price["date"]:
        wyckoff["warning"] = (f"Wyckoff read ends at {computed['as_of']}: Yahoo's history has no close "
                              f"for {price['date']} yet")
    fib = update_fib(db, df, price, prior.get("prior_fib", {}), exchange, settled)
    dma = update_dma(db, df, price, prior.get("prior_dma", {}), exchange, settled)
    vpoc = write_vpoc(db, fetch_vpoc(df, price), prior.get("prior_vpoc", {}), exchange, settled)
    confidence = confidence_signals(price, wyckoff, fib, dma, vpoc, thesis_mode=cfg.get("thesis_mode"))

    delivery = {"written": False, "result": {"error": "not an NSE-listed ticker"}}
    if ticker.endswith(".NS"):
        delivery = update_delivery(db, ticker)

    short_volume = {"written": False, "result": {"error": "not a US-listed config"}}
    if exchange in US_EXCHANGES:
        short_volume = update_short_volume(db, ticker, exchange)

    weekly = compute_weekly_signal(df, cfg.get("watch_level"), exchange=exchange)

    flags = diff_and_flag(
        price=price,
        prior_price=prior.get("prior_price", {}),
        wyckoff=wyckoff,
        prior_wyckoff=prior.get("prior_wyckoff", {}),
        fib=fib,
        dma=dma,
        prior_dma=prior.get("prior_dma", {}),
        delivery=delivery.get("result") if delivery.get("written") else None,
        thesis_mode=cfg.get("thesis_mode"),
        watch_level=cfg.get("watch_level"),
        weekly_close=weekly.get("weekly_close"),
        weekly_volume=weekly.get("weekly_volume"),
        weekly_avg_volume_20w=weekly.get("weekly_avg_volume_20w"),
        weeks_below_watch=weekly.get("weeks_below_watch"),
    )

    db.commit()
    db.close()

    return {
        "status": "success",
        "slug": slug,
        **({} if settled else {"warning": "session not settled: price, wyckoff, fib, dma and vpoc "
                                          "are reported but not saved; re-run after the close"}),
        "price": price,
        "wyckoff": wyckoff,
        "fib": fib,
        "dma": dma,
        "vpoc": vpoc,
        "delivery": delivery,
        "short_volume": short_volume,
        "confidence_signals": confidence,
        "flags": flags,
    }


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: python -m stock_tracker.utils.update_run <slug>", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(update_run(sys.argv[1]), indent=2, default=str))


if __name__ == "__main__":
    main()
