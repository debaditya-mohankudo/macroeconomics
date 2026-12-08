"""Scriptable DuckDuckGo search for the stock-tracker news step (Step 3, Pass 1).

FALLBACK ONLY as of 2026-08-31: Step 3 now drives both news passes through
Safari (a real browser session isn't rate-limited the way this endpoint is
-- it blocked on 2 of 6 queries in a single run while the Safari news
vertical returned every one). This module stays for the case where Safari
itself is unavailable; see docs/methodology/20-signals.md Step 3.

WebSearch (the Claude tool) has repeatedly returned stale, irrelevant results
for Indian equities -- e.g. 2020 IPO-era pages for a stock that moved 6% on a
same-day catalyst. DuckDuckGo's HTML endpoint, hit as a POST with a browser
User-Agent, returns clean {title, url, snippet} rows with good relevance and
no API key.

Caveats, by design not worked around here:
  * These are WEB results, not a news vertical -- no reliable per-item
    timestamp and no true newest-first sort. Recency comes from Step 3's
    Pass 2 (Safari -> DDG News vertical, &iar=news&df=w). This is the broad
    relevance sweep, not the date-ordered one.
  * The endpoint is unofficial. Under repeated rapid calls DDG serves an
    "anomaly" interstitial instead of results; this module detects that and
    raises rather than returning junk. Keep it to a handful of queries/run.
  * Markup is unofficial and can change; parsing is deliberately loose.

Usage:
    python -m stock_tracker.utils.ddg_news "Happiest Minds ITC Infotech" ["query 2" ...]
    -> JSON list of {query, title, url, snippet} to stdout

    from stock_tracker.utils.ddg_news import search
    rows = search("Happiest Minds ITC Infotech", region="in-en", timelimit="w")
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request

_ENDPOINT = "https://html.duckduckgo.com/html/"
_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)
_BLOCK_RE = re.compile(r'<div class="result results_links.*?</div>\s*</div>\s*</div>', re.S)
_A_RE = re.compile(r'class="result__a"[^>]*>(.*?)</a>', re.S)
_URL_RE = re.compile(r'class="result__url"[^>]*>(.*?)</a>', re.S)
_SNIP_RE = re.compile(r'class="result__snippet"[^>]*>(.*?)</a>', re.S)


class DDGBlocked(RuntimeError):
    """DuckDuckGo served an anomaly / rate-limit interstitial instead of results."""


def _strip(fragment: str | None) -> str | None:
    if not fragment:
        return None
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip() or None


def search(
    query: str,
    *,
    region: str = "in-en",
    timelimit: str | None = "w",
    max_results: int = 10,
    retries: int = 2,
) -> list[dict]:
    """Return up to `max_results` {title, url, snippet} dicts for `query`.

    `timelimit`: one of d/w/m/y or None. `region`: DDG `kl` value
    ("in-en" for India-English). Raises DDGBlocked on an anomaly page.
    """
    form = {"q": query, "kl": region}
    if timelimit:
        form["df"] = timelimit
    body = urllib.parse.urlencode(form).encode()

    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            _ENDPOINT,
            data=body,
            headers={
                "User-Agent": _UA,
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "text/html",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                page = resp.read().decode("utf-8", "replace")
        except Exception as exc:  # network hiccup -- retry
            last_exc = exc
            time.sleep(1.5 * (attempt + 1))
            continue

        if "anomaly-modal" in page or "If this error persists" in page:
            last_exc = DDGBlocked(f"DDG anomaly page for query: {query!r}")
            time.sleep(2.0 * (attempt + 1))
            continue

        rows: list[dict] = []
        for block in _BLOCK_RE.findall(page):
            title = _strip(_A_RE.search(block).group(1)) if _A_RE.search(block) else None
            url = _strip(_URL_RE.search(block).group(1)) if _URL_RE.search(block) else None
            snip = _strip(_SNIP_RE.search(block).group(1)) if _SNIP_RE.search(block) else None
            if not title or not url:
                continue
            if not url.startswith("http"):
                url = "https://" + url
            rows.append({"title": title, "url": url, "snippet": snip})
            if len(rows) >= max_results:
                break
        return rows

    raise last_exc if last_exc else DDGBlocked(f"no result for query: {query!r}")


def _main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    out = []
    for q in argv:
        try:
            for row in search(q):
                out.append({"query": q, **row})
        except DDGBlocked as exc:
            print(f"# blocked: {exc}", file=sys.stderr)
        time.sleep(1.0)  # be polite between queries
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
