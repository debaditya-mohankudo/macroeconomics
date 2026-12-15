import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import overnight_headlines as oh  # noqa: E402


def at(day, hour):
    return dt.datetime(2026, 12, day, hour, tzinfo=oh.IST)


def test_last_close_skips_weekend():
    assert oh.last_close(at(14, 8)) == at(11, 15).replace(minute=30)


def test_story_carried_by_more_outlets_ranks_first():
    rows = [
        (at(14, 16), "Gold prices ease in Mumbai bullion market", "A"),
        (at(14, 20), "India US sign interim trade deal at G20", "B"),
        (at(14, 21), "US, India announce interim trade deal", "C"),
    ]
    top = oh.cluster(rows)[0]
    assert top["outlets"] == {"B", "C"}


def test_all_feeds_failing_is_not_reported_as_no_news(monkeypatch, capsys):
    def boom(url):
        raise OSError("down")

    monkeypatch.setattr(oh, "fetch", boom)
    monkeypatch.setattr(sys, "argv", ["overnight_headlines.py"])
    oh.main()
    out = capsys.readouterr().out
    assert "FAILED feeds (4 of 4)" in out and "not evidence of no news" in out
