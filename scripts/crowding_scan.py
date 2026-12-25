"""Cross-asset crowding scan: how stretched is each trade against its own history.

For each asset: distance above the 200-day average and 6-month return, each as a
percentile of the asset's own last 5 years, plus the same two numbers at the
asset's 52-week peak (the calibration for "what did a top look like").

    uv run python scripts/crowding_scan.py [--period 5y] [TICKER=label ...]

Read-only. Price extension is one leg of euphoria; it says nothing about flows or
positioning, so use it with the risk-regime-tier-allocation graph's other nodes.
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.append(str(Path(__file__).resolve().parent.parent))
from stock_tracker.utils.settled_close import daily_closes  # noqa: E402

ASSETS = {
    "gold": "GC=F", "silver": "SI=F", "copper": "HG=F", "brent": "BZ=F",
    "sp500": "^GSPC", "nasdaq100": "^NDX", "semis_sox": "^SOX", "russell2000": "^RUT",
    "nvidia": "NVDA", "micron": "MU", "hang_seng": "^HSI", "china_internet": "KWEB",
    "china_broad": "MCHI", "bitcoin": "BTC-USD",
    "nifty50": "^NSEI", "midcap150": "NIFTYMIDCAP150.NS", "smallcap250": "NIFTYSMLCAP250.NS",
}


def scan(period: str, assets: dict[str, str]) -> pd.DataFrame:
    rows = []
    for label, tk in assets.items():
        try:
            c = daily_closes(tk, period=period, adjusted=True)
        except Exception as exc:  # noqa: BLE001 - feed errors should not stop the scan
            print(f"{label}: {exc}", file=sys.stderr)
            continue
        if len(c) < 400:
            print(f"{label}: only {len(c)} bars, skipped", file=sys.stderr)
            continue
        ext = c / c.rolling(200).mean() - 1
        r6 = c / c.shift(126) - 1
        pct = lambda s: float((s.dropna() <= s.iloc[-1]).mean() * 100)  # noqa: E731
        win = c.iloc[-252:]
        pk = win.idxmax()
        rows.append({
            "asset": label, "asof": c.index[-1].date(), "last": round(float(c.iloc[-1]), 2),
            "ext200_%": round(float(ext.iloc[-1] * 100), 1), "ext200_pctile": round(pct(ext)),
            "ret6m_%": round(float(r6.iloc[-1] * 100), 1), "ret6m_pctile": round(pct(r6)),
            "off_52w_high_%": round(float((c.iloc[-1] / win.max() - 1) * 100), 1),
            "peak_date": pk.date(),
            "ext200_at_peak_%": round(float(ext.loc[pk] * 100), 1),
            "ret6m_at_peak_%": round(float(r6.loc[pk] * 100), 1),
        })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--period", default="5y")
    ap.add_argument("extra", nargs="*", help="TICKER=label to add")
    a = ap.parse_args()
    assets = dict(ASSETS)
    assets.update({e.split("=", 1)[1]: e.split("=", 1)[0] for e in a.extra})
    pd.set_option("display.width", 200)
    print(scan(a.period, assets).to_string(index=False))
