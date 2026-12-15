#!/usr/bin/env python3
"""Headlines since the previous NSE close, searched WITHOUT naming a topic.

A search that names a topic only finds what is already suspected (2026-12-15:
the US-India interim trade deal was missed until the user asked for it). These
feeds are generic; stories are ranked by how many outlets carry them.

Always exits 0 so a skill pre-flight still loads.
Replay: --since 2026-12-14T15:30+05:30 --until 2026-12-15T07:15+05:30
"""

import argparse
import datetime as dt
import email.utils
import math
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
GOOGLE = "https://news.google.com/rss/search?hl=en-IN&gl=IN&ceid=IN:en&q="
QUERIES = ["India", "stock market today India", "GIFT Nifty"]
FEEDS = {"ET markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"}
STOP = set("the a an of to in on for and or as at by with from is are be it its this that after "
           "over amid today live updates india indian news why what how says new".split())


def last_close(now):
    """15:30 IST of the latest weekday close before now (exchange holidays not known)."""
    close = now.astimezone(IST).replace(hour=15, minute=30, second=0, microsecond=0)
    while close >= now or close.weekday() > 4:
        close -= dt.timedelta(days=1)
    return close


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "rss-reader"})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return ET.fromstring(response.read()).findall(".//item")
        except Exception:
            if attempt == 2:
                raise
            time.sleep(5)


def words(title):
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in STOP and len(w) > 1}


def cluster(rows):
    """Greedy grouping of (time, title, outlet) rows by overlap with a group's first title."""
    groups = []
    for when, title, outlet in sorted(rows):
        key = words(title)
        for group in groups:
            shared = key & group["key"]
            if len(shared) >= 3 and len(shared) / min(len(key), len(group["key"])) >= 0.4:
                group["outlets"].add(outlet)
                break
        else:
            groups.append({"key": key, "first": when, "title": title, "outlets": {outlet}})
    return sorted(groups, key=lambda g: (-len(g["outlets"]), g["first"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--since", type=dt.datetime.fromisoformat, help="default: last NSE close")
    parser.add_argument("--until", type=dt.datetime.fromisoformat, help="default: now")
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()
    now = dt.datetime.now(IST)
    until = args.until or now
    since = args.since or last_close(until)
    days = max(1, math.ceil((now - since).total_seconds() / 86400))

    urls = {q: GOOGLE + urllib.parse.quote(f"{q} when:{days}d") for q in QUERIES} | FEEDS
    rows, seen, failed = [], set(), []
    for name, url in urls.items():
        try:
            items = fetch(url)
        except Exception as error:
            failed.append(f"{name} ({error})")
            continue
        for item in items:
            try:
                when = email.utils.parsedate_to_datetime(item.findtext("pubDate"))
            except (TypeError, ValueError):
                continue
            title = (item.findtext("title") or "").strip()
            outlet = item.findtext("source") or name
            title = title.removesuffix(f" - {outlet}")
            if title and title not in seen and since <= when <= until:
                seen.add(title)
                rows.append((when, title, outlet))

    print(f"### Headlines {since:%d %b %H:%M} to {until:%d %b %H:%M} IST, no topic searched")
    if failed:
        print(f"FAILED feeds ({len(failed)} of {len(urls)}): {'; '.join(failed)}")
    if not rows:
        print("NO HEADLINES READ: this is not evidence of no news; search by hand.")
    for group in cluster(rows)[: args.top]:
        first = group["first"].astimezone(IST)
        print(f"{len(group['outlets']):>3} outlets  {first:%d %H:%M}  {group['title'][:130]}")


if __name__ == "__main__":
    main()
