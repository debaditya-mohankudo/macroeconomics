"""Cross-run web-search dedup for skill Step 3.

Problem: each /stock-tracker run re-issues the same web-search queries, and
the search results overlap heavily with URLs already inspected (and either
inserted or discarded-as-duplicate) on a prior run -- re-fetching/
re-classifying the same article costs an agent call for zero new
information. `news_tools.py`'s `is_duplicate()` only catches this *after*
a URL has already been fetched and classified; this module lets the
web-search step skip a URL *before* spending a fetch on it at all.

One JSON file per slug: {url: first_seen_date, ...}. Located next to the
tracked DB itself (same directory as cfg["db_path"]) so it travels with
the rest of that stock's tracked state.

Usage (CLI, one URL per line on stdin):
    echo "https://..." | uv run python -m stock_tracker.utils.news_seen mark <slug>
    uv run python -m stock_tracker.utils.news_seen filter <slug> < candidate_urls.txt

Usage (library):
    from stock_tracker.utils.news_seen import load_seen, mark_seen, filter_unseen
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

from stock_tracker.utils.db_init import load_config


def seen_log_path(slug: str) -> Path:
    cfg = load_config(slug)
    db_dir = Path(os.path.expanduser(cfg["db_path"])).parent
    return db_dir / f"{slug}_news_seen.json"


def load_seen(slug: str) -> dict[str, str]:
    """Returns {url: first_seen_date}."""
    path = seen_log_path(slug)
    if not path.exists():
        return {}
    with open(path) as f:
        return json.load(f)


def mark_seen(slug: str, urls: list[str]) -> int:
    """Add any not-already-logged URLs, stamped with today's date. Returns count newly logged."""
    seen = load_seen(slug)
    today = date.today().isoformat()
    new_urls = [u for u in dict.fromkeys(urls) if u and u not in seen]
    if not new_urls:
        return 0
    for u in new_urls:
        seen[u] = today
    path = seen_log_path(slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(seen, f, indent=2, sort_keys=True)
    return len(new_urls)


def filter_unseen(slug: str, urls: list[str]) -> list[str]:
    """Return only the URLs from `urls` not already in the seen log, order preserved."""
    seen = load_seen(slug)
    return [u for u in urls if u not in seen]


def backfill_from_db(slug: str) -> int:
    """Seed the seen log from every URL already recorded in this stock's own
    news_events table -- the real, complete history of articles this tracker
    has already fetched and classified across all past runs (the hook
    server's event log only keeps prompt/tool-name summaries, not the URLs
    themselves, so it can't be mined for this; news_events can). Preserves
    each article's own `date` column rather than stamping today's date.
    Returns count of newly logged URLs."""
    import sqlite3

    cfg = load_config(slug)
    db_path = os.path.expanduser(cfg["db_path"])
    if not os.path.exists(db_path):
        return 0
    db = sqlite3.connect(db_path)
    try:
        rows = db.execute(
            "SELECT url, date FROM news_events WHERE url IS NOT NULL AND url != ''"
        ).fetchall()
    finally:
        db.close()

    seen = load_seen(slug)
    new_count = 0
    for url, article_date in rows:
        if url not in seen:
            seen[url] = article_date
            new_count += 1
    if new_count:
        path = seen_log_path(slug)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            json.dump(seen, f, indent=2, sort_keys=True)
    return new_count


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("mark", "filter", "backfill"):
        print("Usage: news_seen.py mark|filter|backfill <slug>   (URLs on stdin for mark/filter)", file=sys.stderr)
        sys.exit(1)

    action, slug = sys.argv[1], sys.argv[2]

    if action == "backfill":
        n = backfill_from_db(slug)
        print(f"{n} new URL(s) backfilled from news_events")
    elif action == "mark":
        urls = [line.strip() for line in sys.stdin if line.strip()]
        n = mark_seen(slug, urls)
        print(f"{n} new URL(s) logged")
    else:
        urls = [line.strip() for line in sys.stdin if line.strip()]
        print(json.dumps(filter_unseen(slug, urls), indent=2))
