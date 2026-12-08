import json
import sqlite3

import pytest

from stock_tracker.utils import news_seen


@pytest.fixture
def fake_slug(tmp_path, monkeypatch):
    """Point news_seen at an isolated tmp_path DB dir instead of a real config."""
    db_path = tmp_path / "fake_slug.db"

    def fake_load_config(slug):
        return {"db_path": str(db_path)}

    monkeypatch.setattr(news_seen, "load_config", fake_load_config)
    return "fake_slug"


def test_load_seen_empty_when_no_file(fake_slug):
    assert news_seen.load_seen(fake_slug) == {}


def test_mark_seen_writes_new_urls(fake_slug):
    n = news_seen.mark_seen(fake_slug, ["https://a.example/1", "https://b.example/2"])
    assert n == 2
    seen = news_seen.load_seen(fake_slug)
    assert set(seen.keys()) == {"https://a.example/1", "https://b.example/2"}


def test_mark_seen_skips_already_seen_urls(fake_slug):
    news_seen.mark_seen(fake_slug, ["https://a.example/1"])
    n = news_seen.mark_seen(fake_slug, ["https://a.example/1", "https://c.example/3"])
    assert n == 1  # only the new one counted
    assert len(news_seen.load_seen(fake_slug)) == 2


def test_mark_seen_dedupes_within_same_call(fake_slug):
    n = news_seen.mark_seen(fake_slug, ["https://a.example/1", "https://a.example/1"])
    assert n == 1


def test_mark_seen_ignores_empty_strings(fake_slug):
    n = news_seen.mark_seen(fake_slug, ["", "https://a.example/1", ""])
    assert n == 1


def test_filter_unseen_excludes_marked_urls(fake_slug):
    news_seen.mark_seen(fake_slug, ["https://a.example/1"])
    result = news_seen.filter_unseen(
        fake_slug, ["https://a.example/1", "https://b.example/2"]
    )
    assert result == ["https://b.example/2"]


def test_filter_unseen_preserves_order(fake_slug):
    news_seen.mark_seen(fake_slug, ["https://seen.example/x"])
    urls = ["https://c.example/3", "https://seen.example/x", "https://a.example/1"]
    assert news_seen.filter_unseen(fake_slug, urls) == [
        "https://c.example/3",
        "https://a.example/1",
    ]


def test_seen_log_persists_across_calls(fake_slug):
    news_seen.mark_seen(fake_slug, ["https://a.example/1"])
    # A second, independent call should see what the first wrote to disk.
    seen = news_seen.load_seen(fake_slug)
    assert "https://a.example/1" in seen


def test_backfill_from_db_seeds_from_news_events(fake_slug, tmp_path):
    cfg = news_seen.load_config(fake_slug)
    db = sqlite3.connect(cfg["db_path"])
    db.execute(
        "CREATE TABLE news_events (date TEXT, url TEXT, headline TEXT)"
    )
    db.execute(
        "INSERT INTO news_events (date, url, headline) VALUES (?, ?, ?)",
        ("2026-08-01", "https://old.example/story", "headline"),
    )
    db.execute(
        "INSERT INTO news_events (date, url, headline) VALUES (?, ?, ?)",
        ("2026-08-02", "", "no url row, should be skipped"),
    )
    db.commit()
    db.close()

    n = news_seen.backfill_from_db(fake_slug)
    assert n == 1
    seen = news_seen.load_seen(fake_slug)
    assert seen["https://old.example/story"] == "2026-08-01"


def test_backfill_from_db_no_db_returns_zero(fake_slug):
    # No DB file exists yet at all -- should be a no-op, not an error.
    assert news_seen.backfill_from_db(fake_slug) == 0
