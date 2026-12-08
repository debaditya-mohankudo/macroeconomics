"""KOSPI data: KRX investor-type flows, foreign holding of the chip heavyweights
and daily index closes, from Naver's mobile API, cached in fii_dii.db.

    uv run python -m stock_tracker.utils.krx --json flows --days 10
    uv run python -m stock_tracker.utils.krx --json backfill --days 31
    uv run python -m stock_tracker.utils.krx --json hold --code 000660 --days 10
    uv run python -m stock_tracker.utils.krx --json index --days 10

Flows are net buys in 100m KRW (10,000 = 1 trn KRW) for the KOSPI cash market
and KOSPI 200 futures (FUT). Naver returns all-zero rows on KRX holidays, so
only session dates from the KOSPI price history are fetched. Naver has no
investor-level open interest; KRX's own portal (data.krx.co.kr) refuses
scripted access.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from stock_tracker.utils.fetch import http_get
from stock_tracker.utils.graph_metrics import FII_DII_DB
NAVER = "https://m.stock.naver.com/api"
UA = {"User-Agent": "Mozilla/5.0"}
# A day's figures keep moving through the after-hours session (to 20:00 KST).
SETTLED_UTC = "T11:00:00+00:00"
HOLD_CODES = {"000660": "SK hynix", "005930": "Samsung Electronics"}
MARKETS = ("KOSPI", "FUT")

SCHEMA = """
CREATE TABLE IF NOT EXISTS krx_investor_flow (
    date_iso TEXT NOT NULL, market TEXT NOT NULL,   -- KOSPI cash | FUT (KOSPI 200 futures)
    foreign_net REAL, inst_net REAL, retail_net REAL,   -- 100m KRW net buy
    source TEXT NOT NULL, fetched_at TEXT NOT NULL,
    PRIMARY KEY (date_iso, market));
CREATE TABLE IF NOT EXISTS krx_foreign_hold (
    date_iso TEXT NOT NULL, code TEXT NOT NULL,
    hold_pct REAL, foreign_qty REAL, close REAL,
    source TEXT NOT NULL, fetched_at TEXT NOT NULL,
    PRIMARY KEY (date_iso, code));
"""


def _num(s) -> float:
    """Naver prints '+14,216' / '-26,892' / '48.04%'."""
    return float(str(s).replace(",", "").replace("%", "").replace("+", ""))


def _get(url: str):
    return json.loads(http_get(url, timeout=15, headers=UA))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(bizdate: str) -> str:
    return f"{bizdate[:4]}-{bizdate[4:6]}-{bizdate[6:]}"


def store(db: Path = FII_DII_DB) -> sqlite3.Connection:
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    return con


def kospi_closes(pages: int = 3) -> list[tuple[str, float]]:
    """Daily KOSPI closes, oldest first; 40 sessions a page. Also the KRX
    session calendar (holidays are absent)."""
    urls = [f"{NAVER}/index/KOSPI/price?pageSize=40&page={n}" for n in range(1, pages + 1)]
    with ThreadPoolExecutor(pages) as ex:
        pages_rows = list(ex.map(_get, urls))
    return sorted({(r["localTradedAt"][:10], _num(r["closePrice"])) for rows in pages_rows for r in rows})


def _fetch_flow(day_market: tuple[str, str]) -> tuple:
    d, market = day_market
    r = _get(f"{NAVER}/index/{market}/trend?bizdate={d.replace('-', '')}")
    return (d, market, _num(r["foreignValue"]), _num(r["institutionalValue"]),
            _num(r["personalValue"]), f"naver:index/{market}/trend", _now())


def ensure_flows(con, dates: list[str], fetch=_fetch_flow) -> int:
    """Fetch and store the session dates that are not in krx_investor_flow or
    were fetched before the day settled; each (day, market) pair is one
    request, all run through one pool."""
    have = {d for (d,) in con.execute(
        "SELECT date_iso FROM krx_investor_flow WHERE market='KOSPI'"
        " AND fetched_at >= date_iso || ?", (SETTLED_UTC,))}
    missing = [d for d in dates if d not in have]
    with ThreadPoolExecutor(8) as ex:
        rows = list(ex.map(fetch, [(d, m) for d in missing for m in MARKETS]))
    con.executemany("INSERT OR REPLACE INTO krx_investor_flow VALUES (?,?,?,?,?,?,?)", rows)
    con.commit()
    return len(missing)


def ensure_hold(con, n: int = 60, codes=tuple(HOLD_CODES)) -> int:
    """Foreign holding % for each code, last n sessions (one Naver page)."""
    now, rows = _now(), []
    for code in codes:
        for r in _get(f"{NAVER}/stock/{code}/trend?pageSize={n}"):
            rows.append((_iso(r["bizdate"]), code, _num(r["foreignerHoldRatio"]),
                         _num(r["foreignerPureBuyQuant"]), _num(r["closePrice"]),
                         f"naver:stock/{code}/trend", now))
    con.executemany("INSERT OR REPLACE INTO krx_foreign_hold VALUES (?,?,?,?,?,?,?)", rows)
    con.commit()
    return len(rows)


def flows(con, dates: list[str]) -> list[dict]:
    """Stored flows per session: foreign/inst/retail cash and foreign futures."""
    q = {(d, m): (f, i, r) for d, m, f, i, r in con.execute(
        "SELECT date_iso, market, foreign_net, inst_net, retail_net FROM krx_investor_flow")}
    return [{"date": d, "foreign_cash": q[d, "KOSPI"][0], "inst_cash": q[d, "KOSPI"][1],
             "retail_cash": q[d, "KOSPI"][2], "foreign_fut": q[d, "FUT"][0]}
            for d in dates if (d, "KOSPI") in q and (d, "FUT") in q]


def hold(con, code: str = "000660", as_of: str | None = None, n: int = 10) -> list[tuple[str, float]]:
    rows = con.execute("SELECT date_iso, hold_pct FROM krx_foreign_hold WHERE code=?"
                       " AND date_iso <= ? ORDER BY date_iso DESC LIMIT ?",
                       (code, as_of or "9999", n)).fetchall()
    return sorted(rows)


def _pct_changes(closes: list[tuple[str, float]]) -> dict[str, float]:
    return {d: round((c / p - 1) * 100, 2) for (_, p), (d, c) in zip(closes, closes[1:])}


def _sessions(days: int, closes=None) -> list[str]:
    since = (date.today() - timedelta(days=days)).isoformat()
    return [d for d, _ in (closes or kospi_closes()) if d >= since]


# --- CLI: one JSON object on the last stdout line ---------------------------

def cmd_flows(a) -> dict:
    con, closes = store(a.db), kospi_closes()
    dates = _sessions(a.days, closes)
    fetched = ensure_flows(con, dates)
    chg = _pct_changes(closes)
    rows = flows(con, dates)
    for r in rows:
        r["kospi_pct"] = chg.get(r["date"])
    tot = {k: round(sum(r[k] for r in rows), 1)
           for k in ("foreign_cash", "inst_cash", "retail_cash", "foreign_fut")}
    return {"cmd": "flows", "unit": "100m KRW net buy", "fetched": fetched,
            "sessions": len(rows), "totals": tot, "rows": rows}


def cmd_backfill(a) -> dict:
    con = store(a.db)
    dates = _sessions(a.days)
    fetched = ensure_flows(con, dates)
    held = ensure_hold(con, min(max(len(dates) + 5, 10), 60))
    return {"cmd": "backfill", "from": dates[0] if dates else None,
            "to": dates[-1] if dates else None, "sessions": len(dates),
            "fetched": fetched, "hold_rows": held}


def cmd_hold(a) -> dict:
    con = store(a.db)
    ensure_hold(con, min(a.days + 5, 60), [a.code])
    rows = hold(con, a.code, n=a.days)
    return {"cmd": "hold", "code": a.code, "name": HOLD_CODES.get(a.code),
            "rows": [{"date": d, "foreign_hold_pct": h} for d, h in rows],
            "change_pp": round(rows[-1][1] - rows[0][1], 2) if rows else None}


def cmd_index(a) -> dict:
    closes = kospi_closes()
    close, chg = dict(closes), _pct_changes(closes)
    return {"cmd": "index", "rows": [{"date": d, "close": close[d], "pct": chg.get(d)}
                                     for d in _sessions(a.days, closes)]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="KOSPI flows, foreign holding and closes (Naver)")
    ap.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")
    ap.add_argument("--db", type=Path, default=FII_DII_DB)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("flows"); p.add_argument("--days", type=int, default=10)
    p = sub.add_parser("backfill"); p.add_argument("--days", type=int, default=31)
    p = sub.add_parser("hold"); p.add_argument("--code", default="000660"); p.add_argument("--days", type=int, default=10)
    p = sub.add_parser("index"); p.add_argument("--days", type=int, default=10)
    a = ap.parse_args(argv)
    try:
        out = {"flows": cmd_flows, "backfill": cmd_backfill, "hold": cmd_hold, "index": cmd_index}[a.cmd](a)
    except Exception as e:  # one JSON object either way, for the mac wrapper
        out = {"error": f"{type(e).__name__}: {e}"}
    print(json.dumps(out))
    return 1 if "error" in out else 0


if __name__ == "__main__":
    sys.exit(main())
