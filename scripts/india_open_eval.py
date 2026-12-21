"""Score the India-open graph run against GIFT arithmetic and a price regression.

Reads the hand-keyed table (docs/review/2026-12-22-india-open-eval/keyed.csv), checks every
number in it against the text of its watch_next row, takes opens and closes from NSE's daily
index files, and compares, per session and using only data available at the pass time:
  A     GIFT last less the prior session's bhavcopy basis decayed by calendar days
  B     OLS on ES, NQ, Brent, Nikkei futures, USD/INR and INDA's excess move (expanding window)
  B2    the same with ES and Brent only
  C     the graph run's logged central;  Craw = before the FII-flow trial correction
  zero  no gap
Downloads are cached in ~/project-companion/data/evals/india_open/ so a rerun repeats exactly.

Usage: uv run python scripts/india_open_eval.py   (writes scored.csv beside keyed.csv)
"""
import io
import json
import sqlite3
import urllib.error
import urllib.request
import warnings
from bisect import bisect_right
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent.parent / "docs/review/2026-12-22-india-open-eval"
DATA = Path.home() / "project-companion/data"
CACHE = DATA / "evals/india_open"
IST = "Asia/Kolkata"
FULL = ["ES=F", "NQ=F", "BZ=F", "NKD=F", "INR=X", "inda_x"]
SMALL = ["ES=F", "BZ=F"]


def ro(name):
    return sqlite3.connect(f"file:{DATA / name}?mode=ro", uri=True)


def verify(k):
    """Every keyed number must appear in its row's text; every stored basis must match the DB."""
    wn, gm, bad, quoted = ro("watch_next.db"), ro("graph_metrics.db"), [], []
    for r in k.itertuples():
        body = wn.execute("select body from watch_next where id=?", (r.row_id,)).fetchone()[0]
        text = body.replace(",", "")
        for f in ("gift", "central_logged", "central_raw", "lo", "hi"):
            v = getattr(r, f)
            if pd.notna(v) and f"{v:g}" not in text and f"{v:.1f}" not in text:
                bad.append((r.session, r.row_id, f, v))
        if pd.notna(r.basis):
            prev = r.prev_day.isoformat()
            q = gm.execute("select value from node_metrics where metric=? and as_of=?",
                           (f"nifty_{r.expiry}_basis", prev)).fetchone()
            if q is None:
                quoted.append(r.session)
                if f"{abs(r.basis):g}" not in text:
                    bad.append((r.session, r.row_id, "basis not in row", r.basis))
            elif abs(q[0] - r.basis) > 0.01:
                bad.append((r.session, r.row_id, "basis vs DB", r.basis, q[0]))
    print("verify: mismatches", bad or "none", "| basis quoted from the row:", sorted(set(quoted)))
    return not bad


def nse_day(d):
    """(open, close) of Nifty 50 from NSE's index file, or None on a non-trading day."""
    f = CACHE / f"ind_close_{d:%Y%m%d}.csv"
    if not f.exists():
        url = f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{d:%d%m%Y}.csv"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            f.write_bytes(urllib.request.urlopen(req, timeout=20).read())
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            f.write_text("")
    t = f.read_text()
    if not t.startswith("Index Name"):
        return None
    x = pd.read_csv(io.StringIO(t)).set_index("Index Name").loc["Nifty 50"]
    assert x["Index Date"] == f"{d:%d-%m-%Y}", (d, x["Index Date"])
    return float(x["Open Index Value"]), float(x["Closing Index Value"])


def prices():
    f = CACHE / "prices.pkl"
    if not f.exists():
        import yfinance as yf
        def dl(t, **kw):
            d = yf.download(t, progress=False, auto_adjust=False, **kw)
            d.columns = d.columns.get_level_values(0)
            return d
        out = {"nifty": dl("^NSEI", start="2024-09-01")[["Open", "Close"]].dropna()}
        for t in FULL[:-1] + ["INDA"]:
            s = dl(t, period="700d", interval="60m")["Close"].dropna().tz_convert(IST)
            s.index = s.index + pd.Timedelta(minutes=30 if t == "INDA" else 60)  # bar END, see below
            out[t] = s
        # INDA's first bar starts 09:30 ET and its last (15:30) ends 16:00: +30m is right for the
        # last bar, the only one used, because both INDA reads fall outside US hours.
        pd.to_pickle(out, f)
    return pd.read_pickle(f)


def at(s, t):
    """Last price whose bar had closed by t."""
    i = s.index.searchsorted(t, side="right")
    return float(s.values[i - 1]) if i else np.nan


def features(p, ndays, prev, day, cutoff):
    """Moves from the prior NSE close to the cutoff, from bars that had closed by then."""
    c0 = pd.Timestamp(prev, tz=IST) + pd.Timedelta(hours=15, minutes=30)
    out = {t: np.log(at(p[t], cutoff) / at(p[t], c0)) for t in FULL[:-1]}
    s = p["INDA"]
    i = s.index.searchsorted(c0, side="right")
    if not i:
        return None
    us_day = s.index[i - 1].tz_convert("America/New_York").date()
    j = bisect_right(ndays, us_day)
    if not j:
        return None
    cl = p["close"]
    out["inda_x"] = np.log(at(p["INDA"], cutoff) / float(s.values[i - 1])) - np.log(cl[prev] / cl[ndays[j - 1]])
    return out


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    k = pd.read_csv(HERE / "keyed.csv")
    k["day"] = pd.to_datetime(k.session).dt.date
    off = {}
    d0 = min(k.day)
    for d in pd.date_range(pd.Timestamp(d0) - pd.Timedelta(days=7), max(k.day)):
        x = nse_day(d.date())
        if x:
            off[d.date()] = x
    p = prices()
    n = p["nifty"].copy()
    n.index = pd.to_datetime(n.index).date
    diff = [(d, round(float(n.Open[d]) - off[d][0], 2)) for d in off if d in n.index]
    print("NSE vs yfinance opens: max abs diff", max(abs(x) for _, x in diff), "over", len(diff),
          "| NSE-only days", [str(d) for d in off if d not in n.index])
    for d, (o, c) in off.items():
        n.loc[d] = {"Open": o, "Close": c}
    n = n.sort_index()
    days = list(n.index)
    p["close"] = n.Close
    k["prev_day"] = [max(x for x in days if x < d) for d in k.day]
    ok = verify(k)
    unscored = [str(d) for d in off if d0 <= d and d not in set(k.day)]
    print("NSE sessions in the span with no scorable pass:", unscored)

    rows = []
    for r in k.itertuples():
        cutoff = pd.Timestamp(r.pass_ist, tz=IST)
        lead = pd.Timestamp(r.day, tz=IST) + pd.Timedelta(hours=9, minutes=15) - cutoff
        tr = []
        for a, b in zip(days, days[1:]):
            if b > r.day:
                break
            t = pd.Timestamp(b, tz=IST) + pd.Timedelta(hours=9, minutes=15) - lead
            f = features(p, days, a, b, t)
            if f:
                tr.append({**f, "day": b, "gap": np.log(n.Open[b] / n.Close[a])})
        t = pd.DataFrame(tr).set_index("day").dropna()
        prev = n.Close[r.prev_day]
        x = {"session": r.session, "kind": r.kind, "pass": r.pass_ist[-5:], "prev": prev, "open": n.Open[r.day]}
        for name, cols in (("B", FULL), ("B2", SMALL)):
            past = t[t.index < r.day]
            M = np.c_[np.ones(len(past)), past[cols]]
            co = np.linalg.lstsq(M, past.gap, rcond=None)[0]
            x[name] = prev * np.exp(co @ np.r_[1, t.loc[r.day, cols]])
        x["train_n"], x["train_from"], x["train_to"] = len(past), past.index[0], past.index[-1]
        if pd.notna(r.gift):
            e = pd.Timestamp(r.expiry).date()
            x["A"] = r.gift - r.basis * (e - r.day).days / (e - r.prev_day).days
        x |= {"C": r.central_logged, "Craw": r.central_raw, "zero": prev, "lo": r.lo, "hi": r.hi}
        rows.append(x)
    R = pd.DataFrame(rows)
    R.round(2).to_csv(HERE / "scored.csv", index=False)
    print("training rows", R.train_n.min(), "-", R.train_n.max(), "from", R.train_from.min())
    pd.set_option("display.width", 250)
    show = R[["session", "kind", "pass", "prev", "open"]].copy()
    for m in ("A", "B", "B2", "C", "Craw", "zero"):
        show["e" + m] = (R[m] - R.open).round(1)
    print(show.to_string(index=False))

    rng = np.random.default_rng(0)

    def rep(S, title, arms=("A", "B", "B2", "C", "Craw", "zero")):
        print(f"\n## {title} (n={len(S)})")
        for m in arms:
            e = S[m] - S.open
            hit = "" if m == "zero" else f"{(np.sign(S[m] - S.prev) == np.sign(S.open - S.prev)).mean():.0%}"
            print(f"{m:5} MAE {e.abs().mean():6.1f} pts {(e.abs() / S.open).mean():.3%}  median {e.abs().median():5.1f}  bias {e.mean():+6.1f}  dir {hit}")
        for a, b in (("C", "A"), ("Craw", "A"), ("C", "B"), ("A", "B"), ("C", "zero")):
            if a not in arms or b not in arms:
                continue
            d = ((S[a] - S.open).abs() - (S[b] - S.open).abs()).values
            m = d[rng.integers(0, len(d), (20000, len(d)))].mean(1)
            sd = d.std(ddof=1)
            print(f"|{a}|-|{b}| {d.mean():+6.1f} sd {sd:5.1f} 95% [{np.percentile(m, 2.5):+.1f}, {np.percentile(m, 97.5):+.1f}]"
                  f"  wins {(d < 0).sum()}/{len(d)}  n for 10 pts @80%: {int(np.ceil((2.8 * sd / 10) ** 2))}")
        print(f"range held the open {((S.open >= S.lo) & (S.open <= S.hi)).sum()}/{len(S)}, mean width {(S.hi - S.lo).mean():.0f}")

    L, O = R[R.kind == "live"], R[R.kind == "overnight"]
    trial = L.C != L.Craw
    rep(L, "live GIFT")
    rep(L[~trial], "live GIFT, outside the flow trial")
    rep(L[trial], "live GIFT, flow trial 11-09..11-25")
    rep(L[L.session != "2026-10-12"], "live GIFT, less 10-12 (row stored after the close)")
    rep(O, "overnight, all", ("B", "B2", "C", "Craw", "zero"))
    rep(O[O.A.notna()], "overnight with a GIFT night close")
    if not ok:
        raise SystemExit("keyed table does not match its rows")


if __name__ == "__main__":
    main()
