"""The investor block a /stock-tracker report leads with.

Answers what a holder needs before any thesis talk: how far down the trigger
levels are, what the price assumes, what is dated next, whether price stress is
rising, and how old the tracker's read is. Everything is computed; read-only.

It is a description, not a forecast and not a buy/sell view. The rule behind
`stress` has not been tested against later returns, and it says nothing about
valuation: a stock at its high can read "easing".

CLI: python -m stock_tracker.utils.investor_view <slug> [--json]
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

from stock_tracker.utils.db_init import load_config
from stock_tracker.utils.settled_close import fill_missing_close
from stock_tracker.utils.trading_date import effective_trading_date, week_is_complete

STALE_DAYS = 14
TURN = 20  # sessions the risk comparison looks back
DRAWDOWN_MOVE_PP = 5.0
VOL_RATIO = 1.25


def _num(value):
    """A finite float, or None for anything a source left blank."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _pct(a: float, b: float) -> float:
    return round((a / b - 1) * 100, 1)


def weekly_closes(close: pd.Series, exchange: str, now: datetime = None) -> pd.Series:
    """Closes of completed weeks only: a trigger is judged on these."""
    weekly = close.resample("W-FRI").last().dropna()
    if len(weekly) and not week_is_complete(weekly.index[-1].date(), now, exchange=exchange):
        weekly = weekly.iloc[:-1]
    return weekly


def _weeks_below(weekly: pd.Series, level: float) -> int:
    n = 0
    for c in weekly.iloc[::-1]:
        if c >= level:
            break
        n += 1
    return n


def downside(price: float, weekly: pd.Series, soft, hard) -> dict:
    """Distance to each trigger. The soft tier is met on two weekly closes, the hard on one."""
    out = {}
    for name, level, needed in (("soft", _num(soft), 2), ("hard", _num(hard), 1)):
        if level is None:
            out[name] = None
            continue
        weeks = _weeks_below(weekly, level)
        out[name] = {"level": level, "distance_pct": _pct(level, price),
                     "weeks_below": weeks, "met": weeks >= needed}
    return out


def price_stress(close: pd.Series, levels: dict) -> dict:
    """rising / steady / easing, with the facts that decided it.

    Rising: a trigger is met, or two of the three stress facts hold. Easing: none
    hold, the drawdown has narrowed, and price is above its 200DMA.
    """
    met = [f"{n} trigger met" for n in ("hard", "soft") if (levels.get(n) or {}).get("met")]
    if len(close) < 200 + TURN:
        short = [f"only {len(close)} daily bars; needs {200 + TURN}"]
        return {"direction": "rising" if met else "unknown", "why": met + short}
    price = close.iloc[-1]
    peak = close.rolling(252, min_periods=60).max()
    dd = (close / peak - 1) * 100
    dd_now, dd_then = dd.iloc[-1], dd.iloc[-1 - TURN]
    ret = close.pct_change()
    vol = ret.iloc[-TURN:].std() / ret.iloc[-252:].std()
    dma = close.iloc[-200:].mean()

    stress = []
    if price < dma:
        stress.append(f"{abs(_pct(price, dma))}% below 200DMA")
    if dd_now <= dd_then - DRAWDOWN_MOVE_PP:
        stress.append(f"fall from high deepened {dd_then:.0f}% to {dd_now:.0f}% in {TURN} sessions")
    if vol >= VOL_RATIO:
        stress.append(f"daily swings {vol:.1f}x the 1y norm")
    if met or len(stress) >= 2:
        return {"direction": "rising", "why": met + stress}
    if not stress and dd_now >= dd_then + DRAWDOWN_MOVE_PP:
        return {"direction": "easing",
                "why": [f"fall from high narrowed {dd_then:.0f}% to {dd_now:.0f}% in {TURN} sessions",
                        "above 200DMA"]}
    return {"direction": "steady", "why": stress or ["above 200DMA, no stress fact"]}


def own_pe_history(info: dict, net_income: dict, close: pd.Series) -> dict:
    """P/E at each past year-end, on today's share count.

    Prices are split-adjusted, so reported EPS would be on the wrong scale after a
    split; net income over the current share count is not. That count can itself be
    stale after a split, so it must first reproduce the quoted trailing EPS.
    """
    shares, ttm, eps = (_num(info.get(k)) for k in ("sharesOutstanding", "netIncomeToCommon", "trailingEps"))
    if not (shares and ttm and eps) or abs(ttm / shares / eps - 1) > 0.15:
        return {"note": "own history unavailable: share count does not reproduce trailing EPS"}
    pes = {}
    for end, ni in net_income.items():
        past = close[close.index <= pd.Timestamp(end)]
        ni = _num(ni)
        if ni and ni > 0 and len(past):
            pes[str(end)[:10]] = round(float(past.iloc[-1]) * shares / ni, 1)
    if len(pes) < 3:
        return {"note": f"own history unavailable: {len(pes)} usable year-ends"}
    return {"median": round(statistics.median(pes.values()), 1), "year_ends": pes}


def valuation(info: dict, price: float, peers: dict, own: dict) -> dict:
    """Price against earnings, peers, its own past and the mean analyst target."""
    pe = _num(info.get("trailingPE"))
    peer_pes = {t: round(p, 1) for t, p in peers.items() if p}
    target = _num(info.get("targetMeanPrice"))
    return {
        "trailing_pe": round(pe, 1) if pe else None,
        "forward_pe": round(f, 1) if (f := _num(info.get("forwardPE"))) and f > 0 else None,
        "peer_median_pe": round(statistics.median(peer_pes.values()), 1) if len(peer_pes) >= 2 else None,
        "peer_pes": peer_pes,
        "own_history": own,
        "target_mean": round(target, 2) if target else None,
        "target_vs_price_pct": _pct(target, price) if target else None,
        "analysts": info.get("numberOfAnalystOpinions"),
    }


def next_results(info: dict, today: date) -> dict | None:
    """The next results date, if one is known and still ahead."""
    stamps = [_num(info.get(k)) for k in ("earningsTimestampStart", "earningsTimestamp")]
    days = sorted({datetime.fromtimestamp(s, timezone.utc).date() for s in stamps if s})
    ahead = [d for d in days if d >= today]
    if not ahead:
        return None
    return {"date": ahead[0].isoformat(), "days": (ahead[0] - today).days,
            "estimated": bool(info.get("isEarningsDateEstimate"))}


def read_age(db_path: str, today: date) -> dict:
    """Age of the last checkpoint. Read-only: never creates the DB."""
    path = Path(db_path).expanduser()
    last = None
    if path.exists():
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            last = con.execute("SELECT MAX(date) FROM thesis_checkpoints").fetchone()[0]
        except sqlite3.OperationalError:
            pass
        finally:
            con.close()
    if not last:
        return {"last_checkpoint": None, "days": None, "stale": True}
    days = (today - date.fromisoformat(last)).days
    return {"last_checkpoint": last, "days": days, "stale": days > STALE_DAYS}


def _info(ticker: str) -> dict:
    try:
        return yf.Ticker(ticker).info or {}
    except Exception:  # one missing quote must not lose the block
        return {}


def _net_income(ticker: str) -> dict:
    try:
        return yf.Ticker(ticker).income_stmt.loc["Net Income"].dropna().to_dict()
    except Exception:
        return {}


def _history(ticker: str) -> pd.DataFrame:
    tk = yf.Ticker(ticker)
    return fill_missing_close(tk.history(period="5y", auto_adjust=False), tk.history_metadata)[0]


def build(slug: str) -> dict:
    cfg = load_config(slug)
    ticker, exchange = cfg["yf_ticker"], cfg["exchange"]
    peer_tickers = (cfg.get("sector") or {}).get("peer_tickers") or []
    with ThreadPoolExecutor(8) as pool:
        hist = pool.submit(_history, ticker)
        info_f, income_f = pool.submit(_info, ticker), pool.submit(_net_income, ticker)
        peers = dict(zip(peer_tickers, pool.map(lambda t: _num(_info(t).get("trailingPE")), peer_tickers)))
        df, info, income = hist.result(), info_f.result(), income_f.result()
    session = effective_trading_date(exchange=exchange)
    if df.empty:
        return {"slug": slug, "error": f"no price history for {ticker}"}
    close = df["Close"]
    close.index = close.index.tz_localize(None)
    close = close[close.index <= pd.Timestamp(session)]
    no_close = close.index[-1].date().isoformat() if pd.isna(close.iloc[-1]) else None
    close = close.dropna()
    price = float(close.iloc[-1])
    year = close.iloc[-252:]
    levels = downside(price, weekly_closes(close, exchange), cfg.get("watch_level"), cfg.get("hard_level"))
    return {
        "slug": slug,
        "name": cfg.get("display_name", slug),
        "price": round(price, 2),
        "price_date": close.index[-1].date().isoformat(),
        "missing_close": no_close,
        "thesis_mode": cfg.get("thesis_mode"),
        "downside": levels,
        "from_52w_high_pct": _pct(price, float(year.max())),
        "low_52w": round(float(year.min()), 2),
        "to_52w_low_pct": _pct(float(year.min()), price),
        "worst_1y_fall_pct": round(float((year / year.cummax() - 1).min()) * 100, 1),
        "stress": price_stress(close, levels),
        "valuation": valuation(info, price, peers, own_pe_history(info, income, close)),
        "next_results": next_results(info, session),
        "read_age": read_age(cfg["db_path"], session),
    }


def render(v: dict) -> str:
    if v.get("error"):
        return f"Investor view unavailable: {v['error']}"

    def tier(name, d):
        if d is None:
            return f"{name}: no level set"
        state = "MET" if d["met"] else f"{d['weeks_below']} weekly close below" if d["weeks_below"] else "not met"
        if d["distance_pct"] > 0:
            return f"{name} {d['level']:,.2f} BROKEN (price is {-_pct(v['price'], d['level']):.1f}% under it, {state})"
        return f"{name} {d['level']:,.2f} ({d['distance_pct']:+.1f}%, {state})"

    val, r, age, nxt = v["valuation"], v["stress"], v["read_age"], v["next_results"]
    pe = f"P/E {val['trailing_pe']}" if val["trailing_pe"] else "no trailing P/E (loss-making or not reported)"
    parts = [pe]
    if val["forward_pe"]:
        parts.append(f"forward {val['forward_pe']}")
    parts.append(f"peer median {val['peer_median_pe']}" if val["peer_median_pe"] else "peers n/a")
    own = val["own_history"]
    parts.append(f"own year-end median ~{own['median']} ({len(own['year_ends'])} yrs)" if "median" in own else "own history n/a")
    if val["target_mean"]:
        parts.append(f"mean target {val['target_mean']:,.2f} ({val['target_vs_price_pct']:+.1f}%, {val['analysts'] or '?'} analysts)")
    dated = "no results date found" if not nxt else (
        f"results {nxt['date']} ({nxt['days']}d{', estimated' if nxt['estimated'] else ''})")
    aged = "no checkpoint yet" if age["days"] is None else (
        f"{age['last_checkpoint']} ({age['days']}d old{', STALE: levels may need re-anchoring' if age['stale'] else ''})")
    d = v["downside"]
    missing = [f"WARNING: Yahoo has no {v['missing_close']} close yet; every figure below uses the older price"] if v.get("missing_close") else []
    return "\n".join([
        f"INVESTOR VIEW  {v['name']}  {v['price']:,.2f} ({v['price_date']})",
        *missing,
        f"Price stress: {r['direction']} -- {'; '.join(r['why'])}",
        f"Downside: {tier('soft', d['soft'])} | {tier('hard', d['hard'])} | 52w low close {v['low_52w']:,.2f} ({v['to_52w_low_pct']:+.1f}%)",
        f"Past year: {v['from_52w_high_pct']:+.1f}% from the high; worst fall {v['worst_1y_fall_pct']:.1f}%",
        f"Valuation: {' | '.join(parts)}",
        f"Next dated: {dated}",
        f"Last read: {aged}",
    ])


def main() -> None:
    ap = argparse.ArgumentParser(description="Print the investor block for a tracked stock.")
    ap.add_argument("slug")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    warnings.filterwarnings("ignore")  # yfinance deprecation noise would bury the block
    v = build(args.slug)
    print(json.dumps(v, indent=2, default=str) if args.json else render(v))
    sys.exit(1 if v.get("error") else 0)


if __name__ == "__main__":
    main()
