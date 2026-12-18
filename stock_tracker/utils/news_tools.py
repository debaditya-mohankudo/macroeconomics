"""News-event dedup + insert (skill Step 3's mechanical half).

Classifying a headline's category/sentiment, and deciding which search
results are worth fetching at all, stay judgment calls for the web-search
subagent -- this module only owns the deterministic dedup-and-insert logic
that used to be copy-pasted into SKILL.md as inline Python.

Usage (batch, reads a JSON array of items from stdin):
    uv run python -m stock_tracker.utils.news_tools <db_path> <display_name> <<< '[{...}, ...]'

Each item: {date, headline, source, url, category, sentiment}.
"""
import json
import os
import re
import sqlite3
import sys
from datetime import date, timedelta

NEWS_RETENTION_DAYS = 60

_STOPWORDS = {
    "that", "with", "from", "this", "have", "been", "will", "into", "also",
    "their", "which", "about", "after", "before", "other", "over", "under",
    "more", "some",
}


def extract_keywords(text: str, extra_stopwords: frozenset = frozenset()) -> str:
    stopwords = _STOPWORDS | {w.lower() for w in extra_stopwords}
    tokens = sorted(set(
        w for w in re.findall(r"[a-z]{4,}", text.lower())
        if w not in stopwords
    ))
    return " ".join(tokens)


def is_duplicate(db: sqlite3.Connection, date: str, headline: str, url: str, keywords: str) -> bool:
    """Return True if an existing row covers the same story."""
    if url and db.execute("SELECT 1 FROM news_events WHERE url=?", (url,)).fetchone():
        return True
    if db.execute("SELECT 1 FROM news_events WHERE headline=?", (headline,)).fetchone():
        return True
    new_kws = set(keywords.split())
    if not new_kws:
        return False
    existing = db.execute(
        "SELECT keywords FROM news_events WHERE date=? AND keywords IS NOT NULL", (date,)
    ).fetchall()
    for (kw_str,) in existing:
        shared = new_kws & set(kw_str.split())
        if len(shared) / len(new_kws) > 0.5:
            return True
    return False


def insert_news_event(db: sqlite3.Connection, display_name: str, item: dict) -> dict:
    """Insert `item` if it isn't a dedup of an existing row.

    Returns {"inserted": bool, "keywords": str, "headline": str}.
    """
    kw = extract_keywords(item["headline"], extra_stopwords=frozenset(display_name.split()))
    if is_duplicate(db, item["date"], item["headline"], item.get("url", ""), kw):
        return {"inserted": False, "keywords": kw, "headline": item["headline"]}
    db.execute(
        """INSERT INTO news_events (date, headline, source, url, category, sentiment, keywords)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (item["date"], item["headline"], item["source"], item.get("url"),
         item["category"], item["sentiment"], kw),
    )
    return {"inserted": True, "keywords": kw, "headline": item["headline"]}


def insert_news_events(db_path: str, display_name: str, items: list[dict], slug: str | None = None) -> list[dict]:
    """Insert/dedup `items` into news_events. If `slug` is given, also marks
    every item's URL in that slug's news_seen log (skill Step 3's
    cross-run web-search dedup) -- regardless of whether the item was a
    fresh insert or a same-story duplicate, since either way the URL has
    now been fetched and classified once and doesn't need re-fetching."""
    db = sqlite3.connect(os.path.expanduser(db_path))
    try:
        results = [insert_news_event(db, display_name, item) for item in items]
        db.commit()
    finally:
        db.close()

    if slug:
        from stock_tracker.utils.news_seen import mark_seen
        urls = [item.get("url") for item in items if item.get("url")]
        if urls:
            mark_seen(slug, urls)

    return results


def prune_news_events(db_path: str, days: int = NEWS_RETENTION_DAYS, slug: str | None = None,
                      today: date | None = None) -> int:
    """Delete news_events rows dated before `today - days`. Returns rows deleted.

    With `slug`, first backfills the seen-URL log from news_events, so a pruned
    article's URL stays known and web search doesn't re-fetch and re-insert it.
    Rows with a NULL/empty date are kept (cannot be aged)."""
    if slug:
        from stock_tracker.utils.news_seen import backfill_from_db
        backfill_from_db(slug)
    cutoff = ((today or date.today()) - timedelta(days=days)).isoformat()
    db = sqlite3.connect(os.path.expanduser(db_path))
    try:
        n = db.execute("DELETE FROM news_events WHERE date IS NOT NULL AND date != '' AND date < ?",
                       (cutoff,)).rowcount
        db.commit()
    finally:
        db.close()
    return n


if __name__ == "__main__":
    if sys.argv[1] == "prune":  # news_tools prune <db_path> [slug] [days]
        n = prune_news_events(sys.argv[2], slug=sys.argv[3] if len(sys.argv) > 3 else None,
                              days=int(sys.argv[4]) if len(sys.argv) > 4 else NEWS_RETENTION_DAYS)
        print(f"{n} news_events row(s) pruned")
        sys.exit(0)
    db_path, display_name = sys.argv[1], sys.argv[2]
    slug = sys.argv[3] if len(sys.argv) > 3 else None
    items = json.loads(sys.stdin.read())
    print(json.dumps(insert_news_events(db_path, display_name, items, slug=slug), indent=2))
