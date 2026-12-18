import sqlite3
from datetime import date

from stock_tracker.utils.news_tools import prune_news_events


def test_prune_deletes_only_rows_older_than_cutoff(tmp_path):
    p = tmp_path / "x.db"
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE news_events (date TEXT, headline TEXT)")
    db.executemany("INSERT INTO news_events VALUES (?, ?)",
                   [("2026-10-01", "old"), ("2026-10-16", "edge"), ("2026-12-01", "new"), (None, "undated")])
    db.commit(); db.close()
    assert prune_news_events(str(p), today=date(2026, 12, 15)) == 1  # cutoff 2026-10-16
    db = sqlite3.connect(p)
    assert sorted(r[0] for r in db.execute("SELECT headline FROM news_events")) == ["edge", "new", "undated"]
