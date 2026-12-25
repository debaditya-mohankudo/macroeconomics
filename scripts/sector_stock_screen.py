"""Stock screen inside one sector: who is cheap on its own history, who is stretched.

Prices from yfinance history (reliable); valuation and growth fields from yfinance
`info` (secondary, often stale or missing -- treat as a lead to verify on the
company's filings, not a number to act on).

    uv run python scripts/sector_stock_screen.py it
    uv run python scripts/sector_stock_screen.py it EXTRA.NS ...

Read-only. Says nothing about business quality; pair it with the stock's graph
and `/stock-tracker` run.
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
import yfinance as yf

sys.path.append(str(Path(__file__).resolve().parent.parent))
from stock_tracker.utils.settled_close import daily_closes  # noqa: E402

UNIVERSES = {
    "it": {
        "TCS": "TCS.NS", "Infosys": "INFY.NS", "HCLTech": "HCLTECH.NS", "Wipro": "WIPRO.NS",
        "TechM": "TECHM.NS", "LTIMindtree": "LTM.NS", "Persistent": "PERSISTENT.NS",
        "Coforge": "COFORGE.NS", "Mphasis": "MPHASIS.NS", "Hexaware": "HEXT.NS",
        "KPIT": "KPITTECH.NS", "TataElxsi": "TATAELXSI.NS", "Cyient": "CYIENT.NS",
        "Sonata": "SONATSOFTW.NS", "Birlasoft": "BSOFT.NS", "Zensar": "ZENSARTECH.NS",
        "Mastek": "MASTEK.NS", "HappiestMinds": "HAPPSTMNDS.NS", "OFSS": "OFSS.NS",
        "TataTech": "TATATECH.NS", "Intellect": "INTELLECT.NS", "Newgen": "NEWGEN.NS",
    },
    "defence": {
        "HAL": "HAL.NS", "BEL": "BEL.NS", "MazagonDock": "MAZDOCK.NS",
        "BDL": "BDL.NS", "CochinShip": "COCHINSHIP.NS", "GRSE": "GRSE.NS",
        "SolarInds": "SOLARINDS.NS", "BharatForge": "BHARATFORG.NS",
        "DataPatterns": "DATAPATTNS.NS", "ParasDefence": "PARAS.NS",
        "MTARTech": "MTARTECH.NS", "ZenTech": "ZENTEC.NS",
        "AstraMicro": "ASTRAMICRO.NS", "DCXSystems": "DCXINDIA.NS",
        "PremierExpl": "PREMEXPLN.NS",
    },
}
# per-sector benchmark; the 12m-vs-bench column is read against this
BENCHES = {"it": "^CNXIT", "defence": "MODEFENCE.NS"}
BENCH = "^CNXIT"


def ret(c: pd.Series, n: int) -> float:
    return float((c.iloc[-1] / c.iloc[-n] - 1) * 100) if len(c) > n else float("nan")


def screen(universe: dict[str, str], bench: str = BENCH) -> pd.DataFrame:
    b = daily_closes(bench, period="2y", adjusted=True)
    rows = []
    for name, tk in universe.items():
        try:
            c = daily_closes(tk, period="5y", adjusted=True)
            if len(c) < 260:
                print(f"{name}: only {len(c)} bars, skipped", file=sys.stderr)
                continue
            info = yf.Ticker(tk).info or {}
        except Exception as exc:  # noqa: BLE001 - one bad ticker must not stop the scan
            print(f"{name}: {exc}", file=sys.stderr)
            continue
        ext = c / c.rolling(200).mean() - 1
        rows.append({
            "stock": name, "asof": str(c.index[-1].date()), "mcap_cr": round((info.get("marketCap") or 0) / 1e7),
            "px": round(float(c.iloc[-1]), 1),
            "off_high_%": round(float((c.iloc[-1] / c.iloc[-252:].max() - 1) * 100), 1),
            "vs200dma_%": round(float(ext.iloc[-1] * 100), 1),
            "ext_pctile": round(float((ext.dropna() <= ext.iloc[-1]).mean() * 100)),
            "3m_%": round(ret(c, 64), 1), "12m_%": round(ret(c, 252), 1),
            "12m_vs_bench": round(ret(c, 252) - ret(b, 252), 1),
            "pe": info.get("trailingPE"), "fwd_pe": info.get("forwardPE"),
            "roe_%": round((info.get("returnOnEquity") or float("nan")) * 100, 1),
            "rev_g_%": round((info.get("revenueGrowth") or float("nan")) * 100, 1),
            "margin_%": round((info.get("profitMargins") or float("nan")) * 100, 1),
        })
    df = pd.DataFrame(rows)
    for col in ("pe", "fwd_pe"):
        df[col] = pd.to_numeric(df[col], errors="coerce").round(1)
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sector", choices=sorted(UNIVERSES))
    ap.add_argument("extra", nargs="*")
    ap.add_argument("--json", help="also write the table to this path")
    a = ap.parse_args()
    u = dict(UNIVERSES[a.sector])
    u.update({e.split(".")[0]: e for e in a.extra})
    pd.set_option("display.width", 220)
    df = screen(u, BENCHES.get(a.sector, BENCH)).sort_values("off_high_%")
    print(df.to_string(index=False))
    if a.json:
        df.to_json(a.json, orient="records")
