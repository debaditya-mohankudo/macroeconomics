"""Emit one JSON row per NSE session for the FII Decay Lab artifact's `sessions` collection.

Joins participant_oi (FII index futures / calls / puts, stock futures), fii_dii_daily (cash) and
graph_metrics (Nifty close, India VIX, option-chain max-OI call / put strikes and max pain). A row is written for every session that has participant OI;
cash / price fields are null when their source has no row for that date.

    uv run python scripts/fii_artifact_rows.py [--since YYYY-MM-DD] > rows.json

The artifact's database is written by Claude with the ArtifactData tool (`set` per row, or one `batch`);
the artifact cannot read these SQLite files itself. The page source is scripts/fii_decay_lab.html
(published at https://claude.ai/artifact/MmzTXPjAvufCaBT8o6uZ21; it declares the `db` capability with
rules `sessions` and `events`, both read view / write admin). The `events` collection (dated macro,
policy, expiry and earnings events) is hand-curated from the fii-flows watch_next, not generated here.
"""
import argparse
import json
import sqlite3
from pathlib import Path

DATA = Path.home() / "project-companion" / "data"
NIFTY = ("ontology/india-market-open-signal-domain.json", "nifty_price_structure", "nifty_cash_close")
VIX = ("india_vix", "india_vix_close")


def rows(since: str) -> dict[str, dict]:
    fd = sqlite3.connect(DATA / "fii_dii.db")
    gm = sqlite3.connect(DATA / "graph_metrics.db")
    cash = {d: (f, i) for d, f, i in fd.execute("select date_iso, fii_net, dii_net from fii_dii_daily")}
    nifty = dict(gm.execute("select as_of, value from node_metrics where graph_file=? and node_id=? and metric=?", NIFTY))
    vix = dict(gm.execute("select as_of, value from node_metrics where node_id=? and metric=?", VIX))
    walls = {
        key: dict(gm.execute("select as_of, value from node_metrics where node_id='option_chain_positioning' and metric=?", (metric,)))
        for key, metric in (("cw", "max_ce_oi_strike"), ("pw", "max_pe_oi_strike"), ("mp", "max_pain_strike"))
    }
    others = {}
    for d, c, nf, nc, np_, ns in fd.execute(
        """select date_iso, client_type, fut_idx_long - fut_idx_short, opt_idx_call_long - opt_idx_call_short,
                  opt_idx_put_long - opt_idx_put_short, fut_stk_long - fut_stk_short
           from participant_oi where client_type in ('Client', 'DII', 'Pro') and date_iso >= ?""",
        (since,),
    ):
        others.setdefault(d, {})[c.lower()] = {"nf": nf, "nc": nc, "np": np_, "ns": ns}
    out = {}
    for d, fl, fs, sl, ss, cl, cs, pl, ps in fd.execute(
        """select date_iso, fut_idx_long, fut_idx_short, fut_stk_long, fut_stk_short,
                  opt_idx_call_long, opt_idx_call_short, opt_idx_put_long, opt_idx_put_short
           from participant_oi where client_type like 'FII%' and date_iso >= ? order by date_iso""",
        (since,),
    ):
        f, i = cash.get(d, (None, None))
        out[d] = {
            "date": d,
            "S": nifty.get(d), "vix": vix.get(d),
            "fii": f, "dii": i,
            "nf": fl - fs, "nc": cl - cs, "np": pl - ps, "ns": sl - ss,
            "oi_other": others.get(d),
            "cw": walls["cw"].get(d), "pw": walls["pw"].get(d), "mp": walls["mp"].get(d),
            "src": "participant_oi + fii_dii_daily + graph_metrics (nifty_cash_close, india_vix_close, option_chain_positioning)",
        }
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2000-01-01")
    json.dump(rows(ap.parse_args().since), __import__("sys").stdout, indent=1)
