"""
Gold vs Silver correlation analysis + simple 1-month extrapolation.

What it does
------------
1. Loads ~1 year of daily closes for gold and silver from the local
   commodity_prices.db cache (stock_tracker/utils/commodity_prices.py),
   first pulling only the missing recent days from yfinance.
2. Computes:
   - Price-level correlation
   - Daily-return correlation (the statistically meaningful one)
   - Rolling 30-day correlation (to see if the relationship is stable or drifting)
   - The gold/silver ratio and where today's ratio sits vs. its 1-year range
3. Extrapolates 1 month (21 trading days) forward using a simple random-walk /
   drift-based Monte Carlo simulation seeded with each metal's own historical
   drift and volatility, and enforces the historical return correlation between
   the two so silver keeps behaving like silver (higher beta to gold moves).

This is NOT investment advice, and a 21-day Monte Carlo off 1 year of daily
data has wide error bars -- use it to see a *range* of plausible outcomes,
not a prediction.

Requirements
------------
pip install yfinance pandas numpy matplotlib --break-system-packages

Usage
-----
python gold_silver_correlation.py
    Tops up the local price cache from yfinance and runs the full analysis.

python gold_silver_correlation.py --csv gold.csv silver.csv
    Use your own CSVs instead (each needs a 'Date' and 'Close' column) --
    useful if yfinance / network access is blocked in your environment,
    or you want to reuse a data export from your broker/data connector.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def fetch_yfinance(period="1y", gold_ticker="GLD", silver_ticker="SLV"):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from stock_tracker.utils.commodity_prices import load_closes, refresh

    refresh((gold_ticker, silver_ticker), period=max(period, "2y", key=_period_days))
    start = (pd.Timestamp.today() - pd.Timedelta(days=_period_days(period))).date().isoformat()

    def _series(t):
        rows = load_closes(t, start=start)
        return pd.Series({pd.Timestamp(d): c for d, c in rows}, dtype=float)

    gold, silver = _series(gold_ticker), _series(silver_ticker)
    if gold.empty or silver.empty:
        raise RuntimeError(
            "no cached prices and yfinance returned no data (likely blocked network "
            "access in this environment). Re-run with --csv gold.csv silver.csv instead."
        )

    df = pd.concat([gold, silver], axis=1)
    df.columns = ["Gold", "Silver"]
    df = df.dropna()
    return df


def _period_days(period: str) -> int:
    """yfinance-style period ('6mo', '1y', '2y', '30d') -> calendar days."""
    for suffix, days in (("mo", 30), ("y", 365), ("d", 1)):
        if period.endswith(suffix):
            return int(period[: -len(suffix)]) * days
    raise ValueError(f"unsupported period: {period}")


def load_csv(gold_path, silver_path):
    def _load(path):
        d = pd.read_csv(path, parse_dates=["Date"])
        d = d.set_index("Date").sort_index()
        return d["Close"]

    gold = _load(gold_path)
    silver = _load(silver_path)
    df = pd.concat([gold, silver], axis=1)
    df.columns = ["Gold", "Silver"]
    df = df.dropna()
    return df


def analyze(df: pd.DataFrame, outlier_z: float = 6.0):
    returns = df.pct_change().dropna()

    z = (returns - returns.mean()) / returns.std()
    is_outlier = (z.abs() > outlier_z).any(axis=1)
    if is_outlier.any():
        print(f"Excluding {is_outlier.sum()} outlier day(s) (|z| > {outlier_z}) from return stats: "
              f"{[d.date().isoformat() for d in returns.index[is_outlier]]}")
        print()
        returns = returns[~is_outlier]

    price_corr = df["Gold"].corr(df["Silver"])
    return_corr = returns["Gold"].corr(returns["Silver"])

    rolling_corr = returns["Gold"].rolling(30).corr(returns["Silver"])

    ratio = df["Gold"] / df["Silver"]
    ratio_now = ratio.iloc[-1]
    ratio_min, ratio_max, ratio_mean = ratio.min(), ratio.max(), ratio.mean()

    print("=" * 60)
    print("GOLD vs SILVER -- 1 YEAR CORRELATION SUMMARY")
    print("=" * 60)
    print(f"Data points:                 {len(df)}")
    print(f"Date range:                  {df.index[0].date()} to {df.index[-1].date()}")
    print(f"Price-level correlation:     {price_corr:.4f}")
    print(f"Daily-return correlation:    {return_corr:.4f}  <-- the meaningful one")
    print(f"Rolling 30d corr (latest):   {rolling_corr.dropna().iloc[-1]:.4f}")
    print(f"Rolling 30d corr (min/max):  {rolling_corr.min():.4f} / {rolling_corr.max():.4f}")
    print()
    print(f"Gold/Silver ratio today:     {ratio_now:.2f}")
    print(f"Ratio 1y range:              {ratio_min:.2f} - {ratio_max:.2f} (mean {ratio_mean:.2f})")
    if ratio_now < ratio_mean:
        print("  -> Ratio below its 1y average: silver has been outperforming gold recently.")
    else:
        print("  -> Ratio above its 1y average: gold has been outperforming silver recently.")
    print()

    gold_ann_return = returns["Gold"].mean() * 252
    gold_ann_vol = returns["Gold"].std() * np.sqrt(252)
    silver_ann_return = returns["Silver"].mean() * 252
    silver_ann_vol = returns["Silver"].std() * np.sqrt(252)

    print(f"Gold annualized drift/vol:    {gold_ann_return:+.1%} / {gold_ann_vol:.1%}")
    print(f"Silver annualized drift/vol:  {silver_ann_return:+.1%} / {silver_ann_vol:.1%}")
    print(f"Silver/Gold volatility ratio: {gold_ann_vol and silver_ann_vol / gold_ann_vol:.2f}x "
          "(how much more silver swings than gold)")
    print()

    return returns, return_corr


def extrapolate(df: pd.DataFrame, returns: pd.DataFrame, return_corr: float,
                 horizon_days=21, n_sims=10000, seed=42):
    rng = np.random.default_rng(seed)

    mu_g, sig_g = returns["Gold"].mean(), returns["Gold"].std()
    mu_s, sig_s = returns["Silver"].mean(), returns["Silver"].std()

    # Correlated normal shocks preserving the historical return correlation
    cov = np.array([[1.0, return_corr], [return_corr, 1.0]])
    L = np.linalg.cholesky(cov)

    last_gold = df["Gold"].iloc[-1]
    last_silver = df["Silver"].iloc[-1]

    gold_paths = np.empty((n_sims, horizon_days))
    silver_paths = np.empty((n_sims, horizon_days))

    for i in range(n_sims):
        z = rng.standard_normal((horizon_days, 2)) @ L.T
        g_ret = mu_g + sig_g * z[:, 0]
        s_ret = mu_s + sig_s * z[:, 1]
        gold_paths[i] = last_gold * np.cumprod(1 + g_ret)
        silver_paths[i] = last_silver * np.cumprod(1 + s_ret)

    gold_final = gold_paths[:, -1]
    silver_final = silver_paths[:, -1]

    def pct(arr, p):
        return np.percentile(arr, p)

    print("=" * 60)
    print(f"1-MONTH ({horizon_days} trading day) MONTE CARLO EXTRAPOLATION")
    print(f"({n_sims:,} simulated paths, correlation preserved at {return_corr:.2f})")
    print("=" * 60)
    print(f"Gold today:    {last_gold:,.2f}")
    print(f"  P10 / Median / P90:  {pct(gold_final,10):,.2f} / {pct(gold_final,50):,.2f} / {pct(gold_final,90):,.2f}")
    print(f"  Implied range:       {((pct(gold_final,10)/last_gold)-1):+.1%} to {((pct(gold_final,90)/last_gold)-1):+.1%}")
    print()
    print(f"Silver today:  {last_silver:,.2f}")
    print(f"  P10 / Median / P90:  {pct(silver_final,10):,.2f} / {pct(silver_final,50):,.2f} / {pct(silver_final,90):,.2f}")
    print(f"  Implied range:       {((pct(silver_final,10)/last_silver)-1):+.1%} to {((pct(silver_final,90)/last_silver)-1):+.1%}")
    print()
    print("NOTE: This is a statistical projection assuming the past year's drift,")
    print("volatility and cross-correlation persist. It does NOT account for")
    print("macro catalysts (Fed decisions, USD moves, geopolitical shocks) that")
    print("routinely break these assumptions for precious metals. Treat the")
    print("P10-P90 band as a rough uncertainty range, not a forecast.")

    return gold_paths, silver_paths


def plot(df, returns, gold_paths, silver_paths, horizon_days, out_path="gold_silver_analysis.png"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(13, 9))

    # Historical prices (dual axis)
    ax = axes[0, 0]
    ax2 = ax.twinx()
    ax.plot(df.index, df["Gold"], color="#d4a017", label="Gold")
    ax2.plot(df.index, df["Silver"], color="#8a8a8a", label="Silver")
    ax.set_ylabel("Gold (USD)", color="#d4a017")
    ax2.set_ylabel("Silver (USD)", color="#8a8a8a")
    ax.set_title("1-Year Price History")

    # Rolling correlation (outlier days already excluded from `returns`)
    ax = axes[0, 1]
    rolling_corr = returns["Gold"].rolling(30).corr(returns["Silver"])
    ax.plot(rolling_corr.index, rolling_corr, color="#2a6f97")
    ax.axhline(returns["Gold"].corr(returns["Silver"]), color="gray", linestyle="--",
               label="Full-period corr")
    ax.set_title("Rolling 30-Day Return Correlation")
    ax.legend()

    # Scatter of daily returns
    ax = axes[1, 0]
    ax.scatter(returns["Gold"], returns["Silver"], alpha=0.3, s=10, color="#c05621")
    ax.set_xlabel("Gold daily return")
    ax.set_ylabel("Silver daily return")
    ax.set_title("Daily Return Scatter")

    # Monte Carlo fan chart (gold only, sample of paths)
    ax = axes[1, 1]
    for i in range(min(200, gold_paths.shape[0])):
        ax.plot(range(horizon_days), gold_paths[i], color="#d4a017", alpha=0.03)
    median = np.median(gold_paths, axis=0)
    ax.plot(range(horizon_days), median, color="black", linewidth=2, label="Median path")
    ax.set_title("Gold: 1-Month Simulated Paths")
    ax.set_xlabel("Trading days ahead")
    ax.legend()

    fig.tight_layout()
    fig.savefig(out_path, dpi=130)
    print(f"\nSaved chart -> {out_path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", nargs=2, metavar=("GOLD_CSV", "SILVER_CSV"),
                         help="Load from local CSVs instead of yfinance")
    parser.add_argument("--period", default="1y", help="yfinance period (default 1y)")
    parser.add_argument("--gold-ticker", default="GLD",
                         help="yfinance ticker for gold (default GLD ETF, tracks spot; use GC=F for futures)")
    parser.add_argument("--silver-ticker", default="SLV",
                         help="yfinance ticker for silver (default SLV ETF, tracks spot; use SI=F for futures)")
    parser.add_argument("--horizon", type=int, default=21, help="Trading days to extrapolate")
    parser.add_argument("--sims", type=int, default=10000, help="Monte Carlo paths")
    parser.add_argument("--no-plot", action="store_true")
    parser.add_argument("--outlier-z", type=float, default=6.0,
                         help="Exclude return days with |z-score| above this from stats (default 6.0)")
    args = parser.parse_args()

    if args.csv:
        df = load_csv(*args.csv)
    else:
        try:
            df = fetch_yfinance(args.period, args.gold_ticker, args.silver_ticker)
        except Exception as e:
            print(f"ERROR fetching data via yfinance: {e}", file=sys.stderr)
            print("Tip: download historical data yourself (e.g. from your broker, "
                  "NSE/MCX data, or investing.com) and rerun with:\n"
                  "  python gold_silver_correlation.py --csv gold.csv silver.csv",
                  file=sys.stderr)
            sys.exit(1)

    returns, return_corr = analyze(df, outlier_z=args.outlier_z)
    gold_paths, silver_paths = extrapolate(
        df, returns, return_corr, horizon_days=args.horizon, n_sims=args.sims
    )

    if not args.no_plot:
        try:
            plot(df, returns, gold_paths, silver_paths, args.horizon)
        except ImportError:
            print("\n(matplotlib not installed -- skipping chart. "
                  "pip install matplotlib to enable.)")


if __name__ == "__main__":
    main()
