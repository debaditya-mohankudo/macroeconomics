import sqlite3

import pytest

from stock_tracker.utils import announcement_classifier as ac
from stock_tracker.utils import news_seen
from stock_tracker.utils.db_init import init_db


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "s.db"
    init_db(str(db_path)).close()
    cfg = {"db_path": str(db_path), "display_name": "Acme Corp"}
    monkeypatch.setattr(ac, "load_config", lambda slug: cfg)
    monkeypatch.setattr(news_seen, "load_config", lambda slug: cfg)
    return {"db": db_path, "log": str(tmp_path / "log.db")}


def item(**kw):
    base = dict(date="2026-09-21", headline="Acme wins big order", source="NSE",
                url="https://x/1", category="product", sentiment="bullish",
                thesis_effect="supports", materiality="high", confidence=0.9)
    return {**base, **kw}


def run(env, items, **kw):
    return ac.classify_announcements("s", items, log_db_path=env["log"], **kw)


def rows(path, sql):
    return sqlite3.connect(path).execute(sql).fetchall()


def test_valid_confident_item_inserted_and_logged(env):
    r = run(env, [item()])
    assert r["inserted"] == 1 and r["needs_review"] == []
    assert rows(env["db"], "SELECT category FROM news_events") == [("product",)]
    assert rows(env["log"], "SELECT outcome, human_override, price_ret_5d FROM classifier_decisions") == [("inserted", None, None)]


@pytest.mark.parametrize("bad", [
    dict(category="rumour"), dict(thesis_effect="maybe"), dict(confidence=1.2),
    dict(confidence=-0.1), dict(confidence="high"), dict(headline=""),
])
def test_invalid_item_needs_review_never_inserted_nor_seen(env, bad):
    r = run(env, [item(**bad)])
    assert r["inserted"] == 0 and len(r["needs_review"]) == 1
    assert rows(env["db"], "SELECT * FROM news_events") == []
    assert news_seen.load_seen("s") == {}
    assert rows(env["log"], "SELECT outcome FROM classifier_decisions") == [("invalid",)]


def test_malformed_item_does_not_abort_batch(env):
    r = run(env, ["junk", item(url="https://x/2")])
    assert r["inserted"] == 1 and len(r["needs_review"]) == 1


def test_low_confidence_returned_not_inserted_not_seen(env):
    r = run(env, [item(confidence=0.5)])
    assert r["inserted"] == 0 and "0.5" in r["needs_review"][0]["reason"]
    assert news_seen.load_seen("s") == {}
    assert rows(env["log"], "SELECT outcome FROM classifier_decisions") == [("needs_review",)]


def test_threshold_is_per_call(env):
    assert run(env, [item(confidence=0.5)], threshold=0.4)["inserted"] == 1


def test_seen_url_skipped_before_work_and_not_logged(env):
    news_seen.mark_seen("s", ["https://x/1"])
    r = run(env, [item()])
    assert r["skipped_seen"] == ["https://x/1"] and r["inserted"] == 0
    assert rows(env["log"], "SELECT COUNT(*) FROM classifier_decisions") == [(0,)]


def test_duplicate_logged_not_double_inserted(env):
    run(env, [item()])
    r = run(env, [item(url="https://x/other")])  # same headline, new url
    assert r["inserted"] == 0 and r["duplicates"] == 1
    assert rows(env["db"], "SELECT COUNT(*) FROM news_events") == [(1,)]
    assert rows(env["log"], "SELECT outcome FROM classifier_decisions ORDER BY id") == [("inserted",), ("duplicate",)]


def test_schema_exposes_enums():
    s = ac.schema()
    assert "block_deal" in s["enums"]["category"] and s["default_threshold"] == 0.8


def test_enums_match_news_events_check_constraints(tmp_path):
    db = init_db(str(tmp_path / "c.db"))
    for key in ("category", "sentiment"):
        for v in ac.DECISION_SCHEMA[key]:
            cat, sent = (v, "neutral") if key == "category" else ("other", v)
            db.execute("INSERT INTO news_events (category, sentiment) VALUES (?, ?)", (cat, sent))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO news_events (category, sentiment) VALUES ('zzz', 'neutral')")
