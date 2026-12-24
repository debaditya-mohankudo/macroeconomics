"""load_cot: parses gold's 'All' row (not Micro Gold) from a CFTC futures-only
report, derives net = long - short, and is idempotent per as-of date."""
from stock_tracker.utils import graph_metrics as gm

REPORT = """\
MICRO GOLD - COMMODITY EXCHANGE INC.                                                                    Code-088695
Commitments of Traders - Futures Only, {d}
-----
All  :   111,708:    54,739     74,890      8,331      8,284          0     71,354     83,221:    40,354     28,487
GOLD - COMMODITY EXCHANGE INC.                                                                          Code-088691
Commitments of Traders - Futures Only, {d}
-----
     :   Open   :           Non-Commercial       :     Commercial      :       Total         :
All  :   404,725:   226,234     36,127     61,730     70,463    287,985    358,427    385,842:    46,298     18,883
Old  :   404,725:   226,234     36,127     61,730     70,463    287,985    358,427    385,842:    46,298     18,883
"""


def test_parse_takes_gold_not_micro():
    r = gm.parse_cot_gold(REPORT.format(d="November 10, 2026"))
    assert r == {"as_of": "2026-11-10", "open_interest": 404725, "long": 226234,
                 "short": 36127, "spreading": 61730}


def test_load_cot_net_backfill_and_idempotent(tmp_path):
    con = gm.init_db(tmp_path / "m.db")
    days = {None: "November 10, 2026", "2026-11-03": "November 3, 2026"}

    def fetch(d):
        if d not in days:
            raise OSError("404")
        return REPORT.format(d=days[d])

    r = gm.load_cot(con, weeks=2, fetch=fetch)
    assert r["rows"] == 10 and len(r["failed"]) == 1 and "2026-10-27" in r["failed"][0]
    assert r["latest"]["noncomm_net"] == ("2026-11-10", 190107.0)
    assert r["latest"]["noncomm_net_pct_oi"][1] == 46.97
    assert gm.load_cot(con, weeks=2, fetch=fetch)["rows"] == 10
    pts = gm.series(con, gm.COT_NODE, "noncomm_net")
    assert len(pts) == 2


def test_backfill_crosses_the_switch_to_twice_weekly(tmp_path):
    """Mondays and Wednesdays from 2026-12-14, Tuesdays before it."""
    con = gm.init_db(tmp_path / "m.db")
    asked = []

    def fetch(d):
        asked.append(d)
        return REPORT.format(d=gm._d(d or "2026-12-21").strftime("%B %d, %Y"))

    r = gm.load_cot(con, weeks=3, fetch=fetch)
    assert asked == [None, "2026-12-16", "2026-12-14", "2026-12-08", "2026-12-01"]
    assert r["failed"] == []
    assert len(gm.series(con, gm.COT_NODE, "noncomm_net")) == 5
