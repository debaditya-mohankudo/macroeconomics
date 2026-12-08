"""Typed, validated, calibration-logged news classification (skill Step 3).

Keyless: the session agent still supplies every label. This module owns the
closed decision schema, per-item validation, the confidence gate, the insert
(through news_tools.insert_news_events -- dedup is not reimplemented here)
and the classifier_decisions audit trail that a later model-backed variant
would calibrate its threshold from.

Invariants:
- Only accepted items reach insert_news_events, which marks every URL it is
  given as seen. needs_review / rejected URLs are never marked seen, so the
  next run re-judges them.
- Validation is per item; one malformed item never fails the batch.
- Every decision is logged, including needs_review and duplicates.
  URLs already in news_seen are skipped before any work and not logged
  (nothing was decided).
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime

from stock_tracker.utils.db_init import load_config
from stock_tracker.utils.news_seen import filter_unseen
from stock_tracker.utils.news_tools import insert_news_events
from stock_tracker.utils.tool_logging import DEFAULT_TOOL_LOG_DB, init_tool_log_db

# category / sentiment mirror the news_events CHECK constraints in schema/schema.sql.
DECISION_SCHEMA: dict[str, list[str]] = {
    "category": ["block_deal", "promoter", "product", "earnings", "macro", "mna", "other"],
    "sentiment": ["bullish", "bearish", "neutral"],
    # Relation to this stock's thesis / invalidation_trigger. 'unclear' covers
    # configs whose trigger is null or vague, so the agent is never forced to lie.
    "thesis_effect": ["supports", "undermines", "neutral", "unclear"],
    "materiality": ["high", "medium", "low"],
}
REQUIRED_TEXT = ("date", "headline", "source")
DEFAULT_THRESHOLD = 0.8


def schema() -> dict:
    return {
        "enums": DECISION_SCHEMA,
        "confidence": "float in [0, 1]",
        "required_text": list(REQUIRED_TEXT) + ["url (optional)"],
        "default_threshold": DEFAULT_THRESHOLD,
    }


def validate_item(item) -> list[str]:
    """Return a list of problems; empty means the item is valid."""
    if not isinstance(item, dict):
        return ["item is not an object"]
    problems = []
    for key in REQUIRED_TEXT:
        if not isinstance(item.get(key), str) or not item[key].strip():
            problems.append(f"{key} missing or not a non-empty string")
    url = item.get("url")
    if url is not None and not isinstance(url, str):
        problems.append("url is not a string")
    for key, allowed in DECISION_SCHEMA.items():
        if item.get(key) not in allowed:
            problems.append(f"{key}={item.get(key)!r} not in {allowed}")
    conf = item.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        problems.append(f"confidence={conf!r} not a number in [0, 1]")
    return problems


def _log_decisions(rows: list[dict], slug: str, log_db_path: str) -> None:
    db = init_tool_log_db(log_db_path)
    try:
        now = datetime.now().isoformat()
        db.executemany(
            """INSERT INTO classifier_decisions
               (slug, url, headline, category, sentiment, thesis_effect, materiality,
                confidence, outcome, problems, decided_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    slug, r["item"].get("url") if isinstance(r["item"], dict) else None,
                    r["item"].get("headline") if isinstance(r["item"], dict) else None,
                    *(r["item"].get(k) if isinstance(r["item"], dict) else None
                      for k in ("category", "sentiment", "thesis_effect", "materiality")),
                    r["item"].get("confidence") if isinstance(r["item"], dict)
                    and isinstance(r["item"].get("confidence"), (int, float)) else None,
                    r["outcome"], "; ".join(r.get("problems", [])) or None, now,
                )
                for r in rows
            ],
        )
        db.commit()
    finally:
        db.close()


def classify_announcements(
    slug: str,
    items: list[dict],
    threshold: float = DEFAULT_THRESHOLD,
    log_db_path: str = DEFAULT_TOOL_LOG_DB,
) -> dict:
    """Validate, gate, insert and log agent-labelled items for `slug`.

    Returns {inserted, duplicates, needs_review, skipped_seen, schema}.
    needs_review entries are {item, reason} -- invalid items and valid ones
    below `threshold`.
    """
    cfg = load_config(slug)
    urls = [i["url"] for i in items if isinstance(i, dict) and isinstance(i.get("url"), str) and i["url"]]
    unseen = set(filter_unseen(slug, urls))
    skipped_seen, todo = [], []
    for item in items:
        url = item.get("url") if isinstance(item, dict) else None
        if isinstance(url, str) and url and url not in unseen:
            skipped_seen.append(url)
        else:
            todo.append(item)

    decisions, accepted, needs_review = [], [], []
    for item in todo:
        problems = validate_item(item)
        if problems:
            needs_review.append({"item": item, "reason": "invalid: " + "; ".join(problems)})
            decisions.append({"item": item, "outcome": "invalid", "problems": problems})
        elif item["confidence"] < threshold:
            needs_review.append({"item": item, "reason": f"confidence {item['confidence']} < {threshold}"})
            decisions.append({"item": item, "outcome": "needs_review"})
        else:
            accepted.append(item)

    inserted, duplicates = 0, 0
    if accepted:
        results = insert_news_events(
            os.path.expanduser(cfg["db_path"]), cfg["display_name"], accepted, slug=slug
        )
        for item, res in zip(accepted, results):
            inserted += res["inserted"]
            duplicates += not res["inserted"]
            decisions.append({"item": item, "outcome": "inserted" if res["inserted"] else "duplicate"})

    try:
        _log_decisions(decisions, slug, log_db_path)
    except (sqlite3.Error, OSError) as e:  # logging must not undo a completed insert
        return {"inserted": inserted, "duplicates": duplicates, "needs_review": needs_review,
                "skipped_seen": skipped_seen, "log_error": str(e)}
    return {"inserted": inserted, "duplicates": duplicates, "needs_review": needs_review,
            "skipped_seen": skipped_seen}
