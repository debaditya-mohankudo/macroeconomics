"""Nifty vs KOSPI pair lens: the gauges behind a long-Nifty / short-KOSPI
(or the mirror) trade driven by foreign flows, and the entry/exit checklist
from the first observed episode (2026-10-30 -> 11-06).

    uv run python -m stock_tracker.utils.nifty_kospi_pair pair            # table
    uv run python -m stock_tracker.utils.nifty_kospi_pair --json pair     # one JSON object
    uv run python -m stock_tracker.utils.nifty_kospi_pair history --sessions 22

Sources: yfinance (Nifty, Brent, SOX, VIX, FX), fii_dii.db participant_oi
(FII Nifty index futures), and stock_tracker.utils.krx for the Korean side, KOSPI closes included
(Naver flows and SK hynix foreign holding, cached in fii_dii.db). `mac kospi`
in cli-graph wraps both modules.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from stock_tracker.utils import krx
from stock_tracker.utils.graph_metrics import FII_DII_DB
from stock_tracker.utils.settled_close import daily_closes
# KOSPI closes come from krx (Naver), the same source as the flow session calendar
TICKERS = {"nifty": "^NSEI", "brent": "BZ=F", "sox": "^SOX",
           "india_vix": "^INDIAVIX", "usdinr": "INR=X", "usdkrw": "KRW=X"}

# Thresholds from the 2026-11 episode; n=1, so treat them as starting points.
FII_SHORT_ENTRY = -250_000      # net Nifty index futures (contracts)
FII_SHORT_SPENT = -50_000
BRENT_DROP_ENTRY = -10.0        # % over 5 sessions
BRENT_REARM = 105.0             # USD
SOX_DROP_ENTRY = -5.0           # % over 5 sessions
SOX_RECOVERY = 5.0              # % off its 10-session low
VIX_RISE_WARN = 10.0            # % over 5 sessions while Nifty rises


def pct(a: float, b: float) -> float:
    return (b / a - 1) * 100


def fetch_prices(period: str = "1y") -> dict[str, list[tuple[str, float]]]:
    """Daily closes per ticker, fetched concurrently (one request each)."""
    from concurrent.futures import ThreadPoolExecutor

    def one(tk):
        h = daily_closes(tk, period=period, adjusted=True)
        return [(d.strftime("%Y-%m-%d"), float(v)) for d, v in h.items()]

    with ThreadPoolExecutor(len(TICKERS) + 1) as ex:
        kospi = ex.submit(krx.kospi_closes, 7)          # ~280 sessions, > 1y for the z-score
        out = dict(zip(TICKERS, ex.map(one, TICKERS.values())))
        out["kospi"] = kospi.result()
    return out


def spread_stats(nifty: list, kospi: list) -> dict:
    """Nifty % minus KOSPI % over 5 and 20 common sessions, and the 5-session
    spread's z-score against the past year."""
    k = dict(kospi)
    common = [(d, v, k[d]) for d, v in nifty if d in k]
    def spread(n, i):
        return pct(common[i - n][1], common[i][1]) - pct(common[i - n][2], common[i][2])
    last = len(common) - 1
    hist = [spread(5, i) for i in range(5, len(common))]
    mean = sum(hist) / len(hist)
    sd = (sum((x - mean) ** 2 for x in hist) / len(hist)) ** 0.5
    s5 = spread(5, last)
    return {"as_of": common[last][0], "spread_5d": round(s5, 2),
            "spread_20d": round(spread(20, last), 2),
            "spread_5d_z": round((s5 - mean) / sd, 2) if sd else None,
            "sessions": len(common)}


def fii_nifty_futures(db: Path = FII_DII_DB, as_of: str | None = None) -> dict:
    with sqlite3.connect(db) as con:
        rows = con.execute("SELECT date_iso, fut_idx_long, fut_idx_short FROM participant_oi"
                           " WHERE client_type LIKE 'FII%' AND date_iso <= ? ORDER BY date_iso",
                           (as_of or "9999",)).fetchall()
    nets = [(d, lo - sh, lo / (lo + sh) * 100) for d, lo, sh in rows]
    d, net, long_pct = nets[-1]
    trough = min(nets, key=lambda r: r[1])
    covered = (net - trough[1]) / -trough[1] * 100 if trough[1] < 0 else None
    return {"as_of": d, "net": net, "long_pct": round(long_pct, 1),
            "net_5_sessions_ago": nets[-6][1] if len(nets) > 5 else None,
            "min_net_10_sessions": min(n for _, n, _ in nets[-10:]),
            "trough": trough[1], "trough_date": trough[0],
            "covered_pct": round(covered, 1) if covered is not None else None,
            "history_from": nets[0][0]}


def evaluate(s: dict) -> dict:
    """Entry and exit checklist for long Nifty / short KOSPI. Pure: takes the
    snapshot built in main() so it can be tested without the network."""
    fii, kr = s["fii"], s["korea_flows"]
    kospi_chg = {r["date"]: r["kospi_pct"] for r in kr}
    entry = {
        # the short is the fuel, so judge its deepest recent level, before covering
        "fii_heavily_short_nifty": fii["min_net_10_sessions"] <= FII_SHORT_ENTRY,
        "brent_drop_5d": s["brent_5d_pct"] <= BRENT_DROP_ENTRY,
        "foreign_selling_kospi_cash_5d": sum(r["foreign_cash"] for r in kr) < 0,
        "foreign_not_selling_kospi_futures_5d": sum(r["foreign_fut"] for r in kr) >= 0,
        "sox_selloff_5d": s["sox_5d_pct"] <= SOX_DROP_ENTRY,
    }
    hold = s["hynix_hold"]
    exit_ = {
        "nifty_short_fuel_spent": fii["net"] >= FII_SHORT_SPENT,
        "brent_rearmed": s["brent_last"] > BRENT_REARM,
        "india_vix_rising_with_rally": s["vix_5d_pct"] >= VIX_RISE_WARN and s["nifty_5d_pct"] > 0,
        "foreign_buys_kospi_on_down_day": any(
            r["foreign_cash"] > 0 and kospi_chg[r["date"]] < 0 for r in kr),
        "hynix_foreign_hold_stopped_falling": len(hold) >= 4 and hold[-1][1] >= hold[-4][1],
        "sox_recovering": s["sox_off_low_pct"] >= SOX_RECOVERY,
    }
    return {"entry": entry, "entry_score": f"{sum(entry.values())}/{len(entry)}",
            "exit": exit_, "exit_score": f"{sum(exit_.values())}/{len(exit_)}"}


def _upto(series: list, as_of: str) -> list:
    return [(d, v) for d, v in series if d <= as_of]


def build_snapshot(p: dict, con, as_of: str | None = None, sessions: int = 5) -> dict:
    """Readings as of a KOSPI session date (default: the latest). Every series is
    cut at as_of, so a replay sees only what was known that day (US closes for
    the same calendar date land after Seoul's close; see SKILL.md)."""
    as_of = as_of or p["kospi"][-1][0]
    q = {k: _upto(v, as_of) for k, v in p.items()}
    last = {k: v[-1][1] for k, v in q.items()}
    ago = lambda k, n: q[k][-1 - n][1]
    kospi = q["kospi"]
    flows = krx.flows(con, [d for d, _ in kospi[-sessions:]])
    for i, r in enumerate(flows):
        j = len(kospi) - sessions + i
        r["kospi_pct"] = round(pct(kospi[j - 1][1], kospi[j][1]), 2)
    sox10 = [v for _, v in q["sox"][-10:]]
    return {
        "spread": spread_stats(q["nifty"], kospi),
        "nifty_last": round(last["nifty"], 2), "kospi_last": round(last["kospi"], 2),
        "nifty_5d_pct": round(pct(ago("nifty", 5), last["nifty"]), 2),
        "kospi_5d_pct": round(pct(ago("kospi", 5), last["kospi"]), 2),
        "brent_last": round(last["brent"], 2),
        "brent_5d_pct": round(pct(ago("brent", 5), last["brent"]), 2),
        "sox_5d_pct": round(pct(ago("sox", 5), last["sox"]), 2),
        "sox_off_low_pct": round(pct(min(sox10), last["sox"]), 2),
        "vix_last": round(last["india_vix"], 2),
        "vix_5d_pct": round(pct(ago("india_vix", 5), last["india_vix"]), 2),
        "usdinr_5d_pct": round(pct(ago("usdinr", 5), last["usdinr"]), 2),
        "usdkrw_5d_pct": round(pct(ago("usdkrw", 5), last["usdkrw"]), 2),
        "fii": fii_nifty_futures(as_of=as_of),
        "korea_flows": flows,
        "hynix_hold": krx.hold(con, "000660", as_of),
    }


def history(p: dict, con, n: int) -> list[dict]:
    """Replay the checklist on each of the last n KOSPI sessions."""
    out = []
    for d, _ in p["kospi"][-n:]:
        s = build_snapshot(p, con, d)
        v = evaluate(s)
        out.append({"date": d, "spread_5d": s["spread"]["spread_5d"],
                    "spread_5d_z": s["spread"]["spread_5d_z"],
                    "nifty_5d_pct": s["nifty_5d_pct"], "kospi_5d_pct": s["kospi_5d_pct"],
                    "fii_net": s["fii"]["net"], "entry_score": v["entry_score"],
                    "exit_score": v["exit_score"],
                    "entry_on": [k for k, b in v["entry"].items() if b],
                    "exit_on": [k for k, b in v["exit"].items() if b]})
    return out


def history_report(rows: list[dict]) -> str:
    lines = ["date        spread5d    z   Nifty5d  KOSPI5d   FII net  entry exit  exit flags"]
    for r in rows:
        lines.append(f"{r['date']}  {r['spread_5d']:+7.2f} {r['spread_5d_z'] or 0:+5.2f}"
                     f"  {r['nifty_5d_pct']:+6.2f}  {r['kospi_5d_pct']:+7.2f}  {r['fii_net']:>9,}"
                     f"  {r['entry_score']:>4}  {r['exit_score']:>4}  {','.join(r['exit_on'])}")
    return "\n".join(lines)


def report(s: dict, v: dict) -> str:
    sp, fii = s["spread"], s["fii"]
    tick = lambda b: "YES" if b else "no"
    lines = [
        f"Nifty vs KOSPI pair lens (as of {sp['as_of']})",
        f"  spread (Nifty% - KOSPI%): 5d {sp['spread_5d']:+.2f}  20d {sp['spread_20d']:+.2f}"
        f"  5d z vs 1y {sp['spread_5d_z']}",
        f"  Nifty {s['nifty_last']} ({s['nifty_5d_pct']:+.2f}% 5d)   KOSPI {s['kospi_last']}"
        f" ({s['kospi_5d_pct']:+.2f}% 5d)",
        f"  Brent {s['brent_last']} ({s['brent_5d_pct']:+.2f}% 5d)   SOX {s['sox_5d_pct']:+.2f}% 5d,"
        f" {s['sox_off_low_pct']:+.2f}% off 10d low   India VIX {s['vix_last']} ({s['vix_5d_pct']:+.2f}%)",
        f"  USD/INR {s['usdinr_5d_pct']:+.2f}% 5d   USD/KRW {s['usdkrw_5d_pct']:+.2f}% 5d",
        f"  FII Nifty futures net {fii['net']:,} ({fii['as_of']}), long {fii['long_pct']}%,"
        f" trough {fii['trough']:,} on {fii['trough_date']}, covered {fii['covered_pct']}%",
        "  Korea flows (100m KRW): date  KOSPI%  foreign cash  foreign fut  inst  retail",
    ]
    for r in s["korea_flows"]:
        lines.append(f"    {r['date']}  {r['kospi_pct']:+6.2f}  {r['foreign_cash']:+10,.0f}"
                     f"  {r['foreign_fut']:+9,.0f}  {r['inst_cash']:+8,.0f}  {r['retail_cash']:+8,.0f}")
    lines.append("  SK hynix foreign hold %: " + ", ".join(f"{d[4:]} {h}" for d, h in s["hynix_hold"][-5:]))
    lines.append(f"Entry (long Nifty / short KOSPI) {v['entry_score']}")
    lines += [f"  {tick(b):3}  {k}" for k, b in v["entry"].items()]
    lines.append(f"Exit / reversal {v['exit_score']}")
    lines += [f"  {tick(b):3}  {k}" for k, b in v["exit"].items()]
    return "\n".join(lines)


def prepare(p: dict, n_sessions: int, db: Path = FII_DII_DB):
    """Open the Korea store and fill the flow dates and holding the read needs."""
    con = krx.store(db)
    krx.ensure_flows(con, [d for d, _ in p["kospi"][-n_sessions:]])
    krx.ensure_hold(con, min(n_sessions + 10, 60), ["000660"])
    return con


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="one JSON object instead of a table")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("pair", help="today's readings and the entry/exit checklist")
    p.add_argument("--sessions", type=int, default=5, help="KRX sessions in the flow window")
    p = sub.add_parser("history", help="replay the checklist on each recent KOSPI session")
    p.add_argument("--sessions", type=int, default=20)
    a = ap.parse_args(argv)
    cmd = a.cmd or "pair"
    sessions = getattr(a, "sessions", 5)
    try:
        prices = fetch_prices()
        if cmd == "history":
            con = prepare(prices, sessions + 5)
            rows = history(prices, con, sessions)
            out = {"cmd": "history", "rows": rows}
            text = history_report(rows)
        else:
            con = prepare(prices, sessions)
            s = build_snapshot(prices, con, sessions=sessions)
            v = evaluate(s)
            out, text = {"cmd": "pair", **s, **v}, report(s, v)
    except Exception as e:
        out, text = {"error": f"{type(e).__name__}: {e}"}, None
    print(json.dumps(out) if a.json or text is None else text)
    return 1 if "error" in out else 0


if __name__ == "__main__":
    sys.exit(main())
