"""
us_options.py -- US option-chain open-interest summary from Cboe's delayed-quotes feed.

Fetch from `cdn-api.cboe.com` directly (`cdn.cboe.com` 307-redirects there).
Open interest is the prior close's figure; volume and the quote are intraday
(the payload's `timestamp` is ET). Yahoo's chain returns zero OI/IV for most
expiries, so use this instead (Barchart agrees to within ~5% on OI).

Public API:
  fetch_chain(symbol)              -> dict   raw Cboe payload
  summarize(payload, n_expiries)   -> dict   per-expiry call/put OI, put/call ratio, top strikes

CLI:
  uv run python -m stock_tracker.utils.us_options MDB [N_EXPIRIES]
"""
import json
import re
import sys
from collections import defaultdict

from stock_tracker.utils.update_run import _fetch_via_curl

_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/options/{}.json"
_OCC = re.compile(r"^[A-Z]+(\d{6})([CP])(\d{8})$")


def fetch_chain(symbol: str) -> dict:
    return json.loads(_fetch_via_curl(_URL.format(symbol.upper()), timeout=30))


def summarize(payload: dict, n_expiries: int = 6, top: int = 3) -> dict:
    data = payload["data"]
    chain = defaultdict(lambda: {"C": {}, "P": {}})
    for o in data["options"]:
        m = _OCC.match(o["option"])
        if m:
            chain[m[1]][m[2]][int(m[3]) / 1000] = int(o["open_interest"])
    expiries = []
    tot_c = tot_p = 0
    for exp in sorted(chain):
        c, p = chain[exp]["C"], chain[exp]["P"]
        tot_c += sum(c.values())
        tot_p += sum(p.values())
        if len(expiries) < n_expiries:
            top_n = lambda s: sorted(s.items(), key=lambda kv: -kv[1])[:top]
            expiries.append({
                "expiry": f"20{exp[:2]}-{exp[2:4]}-{exp[4:]}",
                "call_oi": sum(c.values()), "put_oi": sum(p.values()),
                "pcr_oi": round(sum(p.values()) / max(sum(c.values()), 1), 2),
                "top_calls": top_n(c), "top_puts": top_n(p),
            })
    return {
        "timestamp": payload["timestamp"], "price": data.get("current_price"),
        "price_chg_pct": data.get("price_change_percent"), "iv30": data.get("iv30"),
        "all_call_oi": tot_c, "all_put_oi": tot_p,
        "all_pcr_oi": round(tot_p / max(tot_c, 1), 2), "expiries": expiries,
    }


if __name__ == "__main__":
    sym = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    print(json.dumps(summarize(fetch_chain(sym), n), indent=2))
