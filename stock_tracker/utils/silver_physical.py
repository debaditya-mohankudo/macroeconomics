"""Physical silver prices in India, rupees per kg. No ETF and no futures.

- IBJA 999: the bullion trade's benchmark, printed AM and PM on working days,
  before 3% GST and making charges. Its page also carries dated history, so a
  missed run catches up.
- Retail: the Goodreturns rate for 1 kg. Indicative, not a dealer's quote, and
  only today's; a day without a run is lost. The page does not say whether GST
  is included, so the gap to IBJA is the raw one.
- Augmont: the digital silver price on its home page, for reference; it never
  alerts, not even when it fails. The page gives no date, so a price is stored
  under the day it was read, and a stale page would not be noticed. It does not
  say whether GST is included.
- MMTC-PAMP 999.9: the refiner behind Paytm's silver, before GST. This is the
  one with the drop alarm. Its site refuses plain requests, so the page is read
  in the `mac browser` daemon. It carries a week of dated rates, so missed days
  catch up.

A run alerts only when an IBJA print is MOVE_PCT or more from the one before,
when the retail gap (to the AM print, once a day) is GAP_POINTS or more from where it last alerted (so a slow
drift still counts), or when a source fails FAILS runs in a row. The first run
stores the history without alerting on it.

The drop alarm also plays a sound SOUND_TIMES times: the MMTC-PAMP rate is
DROP_PCT or more below its highest since the alarm was set. It is set on the
first rate seen, and again at the new price each time it goes off, so the next
alarm needs a further fall of the same size.

CLI: uv run python -m stock_tracker.utils.silver_physical run [--notify] | report
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from stock_tracker.utils.fetch import http_get
from stock_tracker.utils.home import data_path

IST = ZoneInfo("Asia/Kolkata")
URLS = {"ibja": "https://ibjarates.com/",
        "retail": "https://www.goodreturns.in/silver-rates/",
        "augmont": "https://www.augmont.com/",
        "mmtc": "https://www.mmtcpamp.com/gold-silver-rate-today"}
REFERENCE = {"augmont"}  # stored and reported, never alerted on
MMTC_HOST = "mmtcpamp.com"
MMTC_TABLE = "Silver Rate History (Exc. GST)"
MAC = Path("~/bin/mac").expanduser()  # launchd's PATH does not include ~/bin
MOVE_PCT = 2.0
GAP_POINTS = 2.0
DROP_PCT = 6.0
SOUND = "/System/Library/Sounds/Sosumi.aiff"
SOUND_TIMES = 4
FAILS = 2               # one failure is often just a Mac that has no network yet
STALE_DAYS = 6          # longer than any run of market holidays
SANE = (20_000, 2_000_000)  # rupees per kg; outside this the unit or page changed

SCHEMA = """
CREATE TABLE IF NOT EXISTS prints (
  source TEXT NOT NULL, day TEXT NOT NULL, session TEXT NOT NULL,
  rs_per_kg INTEGER NOT NULL, fetched_at TEXT NOT NULL,
  PRIMARY KEY (source, day, session));
CREATE TABLE IF NOT EXISTS gaps (
  day TEXT PRIMARY KEY, gap_pct REAL NOT NULL, baseline INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS drop_alarm (  -- the last row is the alarm in force
  set_on TEXT NOT NULL, rs_per_kg INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  ts TEXT NOT NULL, source TEXT NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS alerts (ts TEXT NOT NULL, text TEXT NOT NULL);
"""

Print = tuple[date, str, int]  # day, session (AM, PM or DAY), rupees per kg


def connect(path: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(Path(path or data_path("silver_physical.db")).expanduser())
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def _rupees(text: str, grams: int = 1000) -> int:
    """A price for `grams` of silver, as whole rupees per kg."""
    value = round(float(re.sub(r"[₹,\s]", "", html.unescape(text))) * 1000 / grams)
    if not SANE[0] <= value <= SANE[1]:
        raise ValueError(f"{value} is not a plausible price per kg")
    return value


def _find(pattern: str, page: str, what: str) -> str:
    m = re.search(pattern, page, re.S)
    if not m:
        raise ValueError(f"{what} not found, the page has changed")
    return m[1]


def _dmy(text: str) -> date:
    return datetime.strptime(text, "%d/%m/%Y").date()


def _fresh(newest: date, today: date) -> None:
    if not 0 <= (today - newest).days <= STALE_DAYS:
        raise ValueError(f"newest rate is dated {newest}")


def parse_ibja(page: str, today: date) -> list[Print]:
    """Every dated print on the page, plus today's table, which carries no date.

    The chart ends at the newest PM rate. If the table shows that same PM rate,
    the table is for that day; otherwise it is ahead of the chart, so today's.
    """
    chart = json.loads(html.unescape(_find(r'id="HdnSilver" value="([^"]*)"', page, "IBJA chart")))
    out = {(_dmy(d), "PM"): _rupees(str(v))
           for d, v in zip(chart["labels"], chart["silverRate"], strict=True)}
    for session, day, rate in re.findall(
            r'data-label="(AM|PM)"><strong>([\d/]+)</strong>.*?data-label="Silver 999">([^<]*)<',
            page, re.S):
        out[_dmy(day), session] = _rupees(rate)
    am, pm = (_find(rf'id="lblSilver999_{s}">([^<]*)<', page, f"IBJA {s} rate").strip()
              for s in ("AM", "PM"))
    last = max(d for d, s in out if s == "PM")
    has_pm = any(c.isdigit() for c in pm)
    day = last if has_pm and _rupees(pm) == out[last, "PM"] else today
    if any(c.isdigit() for c in am):
        out[day, "AM"] = _rupees(am)
    if has_pm:
        out[day, "PM"] = _rupees(pm)
    _fresh(max(d for d, _ in out), today)
    return sorted((d, s, v) for (d, s), v in out.items())


def parse_retail(page: str, today: date) -> list[Print]:
    day = datetime.strptime(
        _find(r"<title>[^<]*?\((\d{1,2} \w+ \d{4})\)", page, "retail date"), "%d %B %Y").date()
    _fresh(day, today)
    return [(day, "DAY", _rupees(_find(r'id="silver-1kg-price">([^<]*)<', page, "retail 1 kg rate")))]


def parse_augmont(page: str, today: date) -> list[Print]:
    rate = _find(r"Digi Silver Price\s*<span[^>]*>\s*([\d,.]+)/g", page, "Augmont silver rate")
    return [(today, "DAY", _rupees(rate, grams=1))]


def parse_mmtc(text: str, today: date) -> list[Print]:
    """The silver history table, from the page's text. The same page has one for gold."""
    table = _find(re.escape(MMTC_TABLE) + r"\s+Date\s+Rate((?:\s+\d\d-\d\d-\d{4}\s+₹[\d,.]+)+)",
                  text, "MMTC-PAMP silver history")
    rows = [(datetime.strptime(d, "%d-%m-%Y").date(), "DAY", _rupees(v, grams=1))
            for d, v in re.findall(r"(\S+)\s+₹(\S+)", table)]
    _fresh(max(d for d, _, _ in rows), today)
    return sorted(rows)


PARSERS = {"ibja": parse_ibja, "retail": parse_retail, "augmont": parse_augmont, "mmtc": parse_mmtc}


def _browser(*args: str) -> str:
    r = subprocess.run([str(MAC), "browser", *args], capture_output=True, text=True, timeout=45)
    if r.returncode:
        raise RuntimeError(f"mac browser {args[0]}: {(r.stdout or r.stderr).strip()[:200]}")
    return json.loads(r.stdout)


def fetch_mmtc() -> str:
    """The page's text. --expect-host makes every call refuse a tab that is not ours."""
    _browser("open", URLS["mmtc"], "--new-window")
    text = ""
    try:
        for _ in range(10):
            time.sleep(2)
            text = _browser("read", "text", "--expect-host", MMTC_HOST)
            if MMTC_TABLE in text:
                break
        return text  # without the table, the parser reports it
    finally:
        _browser("close_tab", "--expect-host", MMTC_HOST)


def fetch_page(source: str) -> str:
    if source == "mmtc":
        return fetch_mmtc()
    raw = http_get(URLS[source], timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    return raw.decode("utf-8", errors="replace")


def _store(con: sqlite3.Connection, source: str, rows: list[Print], ts: str) -> list[str]:
    """Save new or corrected prints; returns the IBJA moves worth an alert."""
    def saved() -> list[sqlite3.Row]:
        return con.execute("SELECT day, session, rs_per_kg FROM prints WHERE source=? "
                           "ORDER BY day, session", (source,)).fetchall()
    before = {(r["day"], r["session"]) for r in saved()}
    con.executemany("INSERT INTO prints VALUES (?,?,?,?,?) ON CONFLICT DO UPDATE SET "
                    "rs_per_kg=excluded.rs_per_kg, fetched_at=excluded.fetched_at "
                    "WHERE rs_per_kg<>excluded.rs_per_kg",
                    [(source, d.isoformat(), s, v, ts) for d, s, v in rows])
    if source != "ibja" or not before:
        return []
    out, series = [], saved()
    for prev, r in zip(series, series[1:]):
        pct = 100 * (r["rs_per_kg"] / prev["rs_per_kg"] - 1)
        # only prints newer than all we had: a late-filled old one is not news
        if (r["day"], r["session"]) > max(before) and abs(pct) >= MOVE_PCT:
            out.append(f"IBJA {pct:+.1f}% to Rs {r['rs_per_kg']:,}/kg ({r['day']} {r['session']})")
    return out


def _check_gap(con: sqlite3.Connection) -> list[str]:
    """Retail over the same day's AM print, measured once a day and then kept.

    Retail can lag an afternoon move in IBJA, so a gap to the PM print would
    jump and fall back with nothing changed at the dealers.
    """
    r = con.execute(
        "SELECT r.day, r.rs_per_kg retail, i.rs_per_kg ibja FROM prints r JOIN prints i "
        "ON i.day=r.day AND i.source='ibja' AND i.session='AM' WHERE r.source='retail' "
        "AND r.day NOT IN (SELECT day FROM gaps) ORDER BY r.day DESC LIMIT 1").fetchone()
    if not r:
        return []
    gap = 100 * (r["retail"] / r["ibja"] - 1)
    base = con.execute("SELECT gap_pct FROM gaps WHERE baseline ORDER BY day DESC LIMIT 1").fetchone()
    moved = base is not None and abs(gap - base["gap_pct"]) >= GAP_POINTS
    con.execute("INSERT INTO gaps VALUES (?,?,?)", (r["day"], gap, int(moved or base is None)))
    return [f"Retail gap over IBJA {base['gap_pct']:.1f}% -> {gap:.1f}% ({r['day']})"] if moved else []


def _drop_level(con: sqlite3.Connection) -> tuple[int, float] | None:
    """The highest MMTC-PAMP rate since the alarm was set, and the rate that sets it off."""
    alarm = con.execute("SELECT * FROM drop_alarm ORDER BY rowid DESC LIMIT 1").fetchone()
    if not alarm:
        return None
    later = con.execute("SELECT MAX(rs_per_kg) FROM prints WHERE source='mmtc' AND day>?",
                        (alarm["set_on"],)).fetchone()[0]
    high = max(alarm["rs_per_kg"], later or 0)
    return high, high * (1 - DROP_PCT / 100)


def _check_drop(con: sqlite3.Connection) -> list[str]:
    r = con.execute("SELECT day, rs_per_kg FROM prints WHERE source='mmtc' "
                    "ORDER BY day DESC LIMIT 1").fetchone()
    if not r:
        return []
    level = _drop_level(con)
    if level and r["rs_per_kg"] > level[1]:
        return []
    con.execute("INSERT INTO drop_alarm VALUES (?,?)", (r["day"], r["rs_per_kg"]))
    if not level:
        return []
    return [f"MMTC-PAMP silver down {100 * (1 - r['rs_per_kg'] / level[0]):.1f}% from "
            f"Rs {level[0]:,} to Rs {r['rs_per_kg']:,}/kg before GST ({r['day']})"]


def run(con: sqlite3.Connection, now: datetime | None = None, fetch=fetch_page) -> dict:
    """Fetch, store and compare. One source failing does not stop the other."""
    now = now or datetime.now(IST)
    ts = now.isoformat(timespec="seconds")
    alerts, errors = [], []
    for source, parse in PARSERS.items():
        error = None
        try:
            rows = parse(fetch(source), now.date())
            with con:
                alerts += _store(con, source, rows, ts)
        except Exception as e:  # recorded and reported, never swallowed
            error = f"{source}: {type(e).__name__}: {e}"
            errors.append(error)
        with con:
            con.execute("INSERT INTO runs VALUES (?,?,?)", (ts, source, error))
        if source in REFERENCE:
            continue
        recent = [r["error"] for r in con.execute(
            "SELECT error FROM runs WHERE source=? ORDER BY rowid DESC LIMIT ?", (source, FAILS + 1))]
        # exactly at the FAILS-th failure, so a long outage alerts once
        if len(recent) >= FAILS and all(recent[:FAILS]) and not (len(recent) > FAILS and recent[FAILS]):
            alerts.append(f"No price, {FAILS} runs in a row. {error}")
    with con:
        drops = _check_drop(con)
        alerts = drops + alerts + _check_gap(con)
        con.executemany("INSERT INTO alerts VALUES (?,?)", [(ts, a) for a in alerts])
    return {"alerts": alerts, "errors": errors, "sound": bool(drops)}


def report(con: sqlite3.Connection, days: int = 7) -> str:
    lines = ["Physical silver, India, Rs per kg (IBJA and MMTC-PAMP are before 3% GST)",
             f"{'day':<12}{'IBJA AM':>10}{'IBJA PM':>10}{'retail':>10}{'gap':>8}{'Augmont':>10}{'MMTC':>10}"]
    for r in con.execute(
            "SELECT p.day, MAX(CASE WHEN session='AM' THEN rs_per_kg END) am, "
            "MAX(CASE WHEN session='PM' THEN rs_per_kg END) pm, "
            "MAX(CASE WHEN source='retail' THEN rs_per_kg END) retail, "
            "MAX(CASE WHEN source='augmont' THEN rs_per_kg END) augmont, "
            "MAX(CASE WHEN source='mmtc' THEN rs_per_kg END) mmtc, "
            "(SELECT gap_pct FROM gaps g WHERE g.day=p.day) gap "
            "FROM prints p GROUP BY p.day ORDER BY p.day DESC LIMIT ?", (days,)):
        gap = "-" if r["gap"] is None else f"{r['gap']:.1f}%"
        am, pm, retail, augmont, mmtc = (f"{f'{r[k]:,}' if r[k] else '-':>10}"
                                         for k in ("am", "pm", "retail", "augmont", "mmtc"))
        lines.append(f"{r['day']:<12}{am}{pm}{retail}{gap:>8}{augmont}{mmtc}")
    if level := _drop_level(con):
        lines.append(f"drop alarm: MMTC at {level[1]:,.0f} or lower ({DROP_PCT:g}% below the high of {level[0]:,})")
    for r in con.execute("SELECT * FROM alerts ORDER BY rowid DESC LIMIT 5"):
        lines.append(f"alert {r['ts'][:16]}  {r['text']}")
    for r in con.execute("SELECT * FROM runs WHERE rowid IN "
                         "(SELECT MAX(rowid) FROM runs GROUP BY source) ORDER BY source"):
        lines.append(f"last run {r['ts'][:16]}  {r['source']}: {r['error'] or 'ok'}")
    return "\n".join(lines)


def notify(alerts: list[str]) -> None:
    # argv, not string-built AppleScript: error text can contain quotes
    subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                    "display notification (item 1 of argv) with title (item 2 of argv)",
                    "-e", "end run", "; ".join(alerts), "Physical silver, India"],
                   check=True, timeout=15)


def play_sound() -> None:
    for _ in range(SOUND_TIMES):
        subprocess.run(["/usr/bin/afplay", SOUND], check=True, timeout=15)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run").add_argument("--notify", action="store_true")
    sub.add_parser("report")
    a = ap.parse_args()
    con = connect()
    code = 0
    if a.cmd == "run":
        result = run(con)
        code = 1 if result["errors"] else 0
        if a.notify and result["alerts"]:
            notify(result["alerts"])
        if a.notify and result["sound"]:
            play_sound()
    print(report(con))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
