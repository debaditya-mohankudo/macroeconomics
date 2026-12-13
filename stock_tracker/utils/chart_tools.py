"""
S/R-annotated candlestick chart + narrative for indexes/tickers (task:b73edc1f).

Distinct from stock_tracker/utils/update_run.py's per-position Wyckoff
pipeline: this is a stateless, ad-hoc "chart <ticker>" tool -- swing-high/low
clustering for multi-band S/R (not Wyckoff SC/AR event detection), rendered
as a plotext terminal candlestick + saved image, with a markdown narrative
matching docs/niftyIT-chart-analsyis.md's structure. Persists to a dedicated
chart_analysis.db (schema/chart_analysis_schema.sql), separate from the
per-stock position DBs.
"""

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import mplfinance as mpf
import pandas as pd
import plotext as plt
import yfinance as yf

from stock_tracker.utils import home

SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "schema" / "chart_analysis_schema.sql"
DEFAULT_DB_PATH = home.data_path("chart_analysis.db")


def init_chart_db(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path = os.path.expanduser(db_path)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA_PATH.read_text())
    db.commit()
    return db


def _download_ohlc(ticker: str, interval: str, period: str | None = None, start: str | None = None):
    df = yf.download(ticker, period=period, start=start, interval=interval, progress=False)
    if df.empty:
        return df
    df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
    df = df.reset_index()
    date_col = "Date" if "Date" in df.columns else "Datetime"
    df = df.rename(columns={date_col: "Date"})
    df["Date"] = df["Date"].dt.tz_localize(None) if df["Date"].dt.tz is not None else df["Date"]
    return df[["Date", "Open", "High", "Low", "Close", "Volume"]]


# yfinance period strings, nearest-covering, keyed to how far back an
# incremental top-up needs to reach -- a handful of bars past the last
# cached date is always well inside "1mo" for weekly/monthly bars.
_INCREMENTAL_PERIOD = {"1d": "5d", "1wk": "1mo", "1mo": "3mo"}


def fetch_weekly_ohlc(ticker: str, period: str = "3y", interval: str = "1wk",
                       db_path: str = DEFAULT_DB_PATH):
    cached_df = None
    expanded_db_path = os.path.expanduser(db_path)
    if os.path.exists(expanded_db_path):
        conn = sqlite3.connect(expanded_db_path)
        try:
            cached_df = pd.read_sql_query(
                "SELECT date as Date, open as Open, high as High, low as Low, close as Close, volume as Volume "
                "FROM index_price_history WHERE ticker = ? AND interval = ? ORDER BY date",
                conn, params=(ticker, interval),
            )
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            cached_df = None
        conn.close()

    if cached_df is not None and not cached_df.empty:
        cached_df["Date"] = pd.to_datetime(cached_df["Date"])
        top_up_period = _INCREMENTAL_PERIOD.get(interval, "1mo")
        new_df = _download_ohlc(ticker, interval, period=top_up_period)
        df = pd.concat([cached_df, new_df], ignore_index=True) if not new_df.empty else cached_df
        return df.drop_duplicates(subset="Date", keep="last").sort_values("Date").reset_index(drop=True)

    df = _download_ohlc(ticker, interval, period=period)
    if df.empty:
        raise ValueError(f"No price data returned for {ticker}")
    return df


def detect_swing_points(df, window: int = 3):
    """Local-max/min swing highs/lows over a +/-window bar neighbourhood."""
    highs, lows = df["High"].tolist(), df["Low"].tolist()
    swing_highs, swing_lows = [], []
    n = len(df)
    for i in range(n):
        lo, hi = max(0, i - window), min(n, i + window + 1)
        if highs[i] == max(highs[lo:hi]):
            swing_highs.append((df["Date"].iloc[i], highs[i]))
        if lows[i] == min(lows[lo:hi]):
            swing_lows.append((df["Date"].iloc[i], lows[i]))
    return swing_highs, swing_lows


def cluster_levels(points, tolerance_pct: float = 2.5, max_bands: int = 6):
    """Cluster (date, price) swing points into S/R bands within tolerance_pct of each other."""
    if not points:
        return []
    prices = sorted(p for _, p in points)
    bands = []
    current = [prices[0]]
    for p in prices[1:]:
        if (p - current[-1]) / current[-1] * 100 <= tolerance_pct:
            current.append(p)
        else:
            bands.append(current)
            current = [p]
    bands.append(current)
    result = [
        {
            "price": round(sum(b) / len(b), 2),
            "band_low": round(min(b), 2),
            "band_high": round(max(b), 2),
            "touch_count": len(b),
        }
        for b in bands
    ]
    result.sort(key=lambda x: x["touch_count"], reverse=True)
    return result[:max_bands]


def build_levels(df, tolerance_pct: float = 2.5, max_bands: int = 6):
    swing_highs, swing_lows = detect_swing_points(df)
    current_price = float(df["Close"].iloc[-1])

    resistance_bands = [
        b for b in cluster_levels(swing_highs, tolerance_pct, max_bands=100) if b["price"] > current_price
    ]
    support_bands = [
        b for b in cluster_levels(swing_lows, tolerance_pct, max_bands=100) if b["price"] <= current_price
    ]
    for b in resistance_bands:
        b["role"] = "resistance"
    for b in support_bands:
        b["role"] = "support"

    # Cap each role by touch_count independently, then combine -- otherwise a
    # ticker with more resistance than support history (or vice versa) can
    # crowd out the weaker side entirely under a single global cap.
    per_role_cap = max(1, max_bands // 2)
    top_resistance = sorted(resistance_bands, key=lambda x: x["touch_count"], reverse=True)[:per_role_cap]
    top_support = sorted(support_bands, key=lambda x: x["touch_count"], reverse=True)[:per_role_cap]
    levels = sorted(top_resistance + top_support, key=lambda x: x["price"], reverse=True)
    return levels, current_price


def classify_phase(df, current_price: float) -> str:
    """Coarse phase label from price's position relative to its own range history."""
    closes = df["Close"]
    all_time_high = float(closes.max())
    all_time_low = float(closes.min())
    range_span = all_time_high - all_time_low or 1.0
    pos = (current_price - all_time_low) / range_span

    recent = closes.tail(8)
    trend_up = recent.iloc[-1] > recent.iloc[0]

    if pos > 0.85:
        return "distribution" if not trend_up else "rally"
    if pos < 0.25:
        return "basing" if trend_up else "breakdown"
    return "recovery" if trend_up else "distribution"


def draw_sr_chart(plt_target, df, levels, ticker: str, size: tuple[int, int] | None = None):
    """Draw an OHLC candlestick S/R chart onto any plotext-compatible target
    (the plain `plotext` module, or a textual-plotext widget's `.plt`).

    `size` lets callers pass the actual available terminal/widget size
    (columns, rows) so the candlesticks get as much resolution as the
    surrounding layout allows -- plotext's candlestick glyphs are fixed
    half-block characters, so more plot cells is the only way to sharpen
    them (no marker/antialiasing knob like the line plot has)."""
    dates = df["Date"].dt.strftime("%d/%m/%Y").tolist()
    ohlc = {
        "Open": df["Open"].tolist(),
        "Close": df["Close"].tolist(),
        "High": df["High"].tolist(),
        "Low": df["Low"].tolist(),
    }
    plt_target.clear_figure()
    plt_target.date_form("d/m/Y")
    plt_target.candlestick(dates, ohlc)
    plt_target.plotsize(*(size or (160, 45)))
    for lvl in levels:
        color = "red" if lvl["role"] == "resistance" else "green"
        plt_target.hline(lvl["price"], color)
    plt_target.title(f"{ticker} weekly")
    plt_target.theme("clear")


def render_terminal_chart(df, levels, ticker: str, image_path: str | None = None):
    draw_sr_chart(plt, df, levels, ticker)
    chart_text = plt.build()
    print(chart_text)
    plt.clear_figure()

    if image_path:
        save_png_chart(df, levels, ticker, image_path)
    return chart_text


def save_png_chart(df, levels, ticker: str, image_path: str):
    """Render an actual raster PNG via mplfinance -- plotext.save_fig() only
    dumps the ANSI/text terminal render, not a real image, so it can't be
    used for this."""
    ohlc = df.set_index("Date")[["Open", "High", "Low", "Close", "Volume"]]
    hlines = [lvl["price"] for lvl in levels]
    colors = ["red" if lvl["role"] == "resistance" else "green" for lvl in levels]
    mpf.plot(
        ohlc,
        type="candle",
        style="charles",
        title=f"{ticker} weekly",
        volume=True,
        hlines=dict(hlines=hlines, colors=colors, linestyle="--"),
        savefig=dict(fname=image_path, dpi=150),
    )


def build_narrative(ticker: str, df, levels, current_price: float, phase: str) -> str:
    prev_close = float(df["Close"].iloc[-2]) if len(df) > 1 else current_price
    change = current_price - prev_close
    change_pct = (change / prev_close * 100) if prev_close else 0.0
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    lines = [
        f"# {ticker} — Chart Analysis (as of {today})",
        "",
        f"Source: weekly candlestick chart, {ticker} @ {current_price:,.2f} "
        f"({change:+,.2f}, {change_pct:+.2f}%)",
        "",
        "## Key horizontal levels",
        "",
        "| Level | Role | Touches |",
        "|---|---|---|",
    ]
    for lvl in levels:
        band = f"{lvl['band_low']:,.0f}-{lvl['band_high']:,.0f}" if lvl["band_low"] != lvl["band_high"] else f"{lvl['price']:,.0f}"
        lines.append(f"| {band} | {lvl['role'].capitalize()} | {lvl['touch_count']} |")

    lines += [
        "",
        "## Price action narrative",
        "",
        f"Current phase read: **{phase}**. Price is at {current_price:,.2f}, "
        f"against a {len(levels)}-band auto-detected level map from swing-high/low clustering "
        f"over the fetched history.",
        "",
        "## Current setup",
        "",
    ]
    nearest_res = min((l for l in levels if l["role"] == "resistance"), key=lambda l: l["price"], default=None)
    nearest_sup = max((l for l in levels if l["role"] == "support"), key=lambda l: l["price"], default=None)
    if nearest_res:
        lines.append(f"- Nearest resistance: {nearest_res['price']:,.2f}")
    if nearest_sup:
        lines.append(f"- Nearest support: {nearest_sup['price']:,.2f}")
    lines += ["", "## Bottom line", "", f"{ticker} is in a **{phase}** phase relative to its recent range."]
    return "\n".join(lines)


def persist_analysis(db, ticker: str, df, levels, current_price: float, period: str,
                      interval: str, narrative_md: str, image_path: str | None):
    analyzed_at = datetime.now(timezone.utc).isoformat()
    rows = [
        (ticker, interval, row["Date"].strftime("%Y-%m-%d"), row["Open"], row["High"], row["Low"], row["Close"], int(row["Volume"]))
        for _, row in df.iterrows()
    ]
    db.executemany(
        "INSERT OR REPLACE INTO index_price_history (ticker, interval, date, open, high, low, close, volume) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    db.execute("DELETE FROM index_sr_levels WHERE ticker = ? AND period = ? AND interval = ?", (ticker, period, interval))
    db.executemany(
        "INSERT OR REPLACE INTO index_sr_levels "
        "(ticker, period, interval, analyzed_at, price, role, band_low, band_high, touch_count) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (ticker, period, interval, analyzed_at, l["price"], l["role"], l["band_low"], l["band_high"], l["touch_count"])
            for l in levels
        ],
    )
    db.execute(
        "INSERT OR REPLACE INTO index_chart_analysis "
        "(ticker, period, interval, analyzed_at, current_price, narrative_md, image_path) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (ticker, period, interval, analyzed_at, current_price, narrative_md, image_path),
    )
    db.commit()
    return analyzed_at


def analyze_sr_chart(ticker: str, period: str = "3y", interval: str = "1wk",
                      db_path: str = DEFAULT_DB_PATH) -> dict:
    """Compute levels/phase/narrative and persist, without rendering or
    saving an image -- for callers (e.g. the TUI) that draw the chart
    themselves via draw_sr_chart onto their own plt-like target."""
    df = fetch_weekly_ohlc(ticker, period, interval, db_path=db_path)
    levels, current_price = build_levels(df)
    phase = classify_phase(df, current_price)
    narrative_md = build_narrative(ticker, df, levels, current_price, phase)

    db = init_chart_db(db_path)
    analyzed_at = persist_analysis(db, ticker, df, levels, current_price, period, interval, narrative_md, None)
    db.close()

    return {
        "status": "success",
        "ticker": ticker,
        "df": df,
        "current_price": round(current_price, 2),
        "phase": phase,
        "levels": levels,
        "narrative_md": narrative_md,
        "image_path": None,
        "analyzed_at": analyzed_at,
    }


def plot_sr_chart(ticker: str, period: str = "3y", interval: str = "1wk",
                   save_image: bool = True, db_path: str = DEFAULT_DB_PATH) -> dict:
    df = fetch_weekly_ohlc(ticker, period, interval, db_path=db_path)
    levels, current_price = build_levels(df)
    phase = classify_phase(df, current_price)

    image_path = None
    if save_image:
        safe_ticker = ticker.replace("^", "").replace("/", "_")
        image_path = os.path.expanduser(home.data_path(f"charts/{safe_ticker}_sr_chart.png"))
        os.makedirs(os.path.dirname(image_path), exist_ok=True)

    render_terminal_chart(df, levels, ticker, image_path)
    narrative_md = build_narrative(ticker, df, levels, current_price, phase)

    db = init_chart_db(db_path)
    analyzed_at = persist_analysis(db, ticker, df, levels, current_price, period, interval, narrative_md, image_path)
    db.close()

    return {
        "status": "success",
        "ticker": ticker,
        "current_price": round(current_price, 2),
        "phase": phase,
        "levels": levels,
        "narrative_md": narrative_md,
        "image_path": image_path,
        "analyzed_at": analyzed_at,
    }
