import json

import pytest

from stock_tracker.utils import live_store as ls
from stock_tracker.utils import watch_next_store as wn


@pytest.fixture
def env(tmp_path, monkeypatch):
    cdir = tmp_path / "configs"
    cdir.mkdir()
    monkeypatch.setenv("WATCH_NEXT_DB", str(tmp_path / "wn.db"))
    monkeypatch.setattr(wn, "BACKUP_DIR", tmp_path / "backup")
    monkeypatch.setattr(ls, "CONFIG_DIR", cdir)
    return cdir


def _cfg(cdir, slug, live=None, last=False):
    if live is None:
        text = '{\n  "slug": "%s",\n  "watch_level": 1\n}\n' % slug
    elif last:
        text = '{\n  "slug": "%s",\n  "live": %s\n}\n' % (slug, json.dumps(live))
    else:
        text = '{\n  "slug": "%s",\n  "live": %s,\n  "watch_level": 1\n}\n' % (slug, json.dumps(live))
    p = cdir / f"{slug}.json"
    p.write_text(text)
    return p


def test_missing_db_is_an_error_not_empty(env):
    with pytest.raises(ls.LiveStoreError, match="not found"):
        ls.read("a")


def test_unknown_slug_is_an_error_not_empty(env):
    _cfg(env, "a"); _cfg(env, "b")
    ls.put("a", {"as_of": "2026-10-01"}, backup=False)
    with pytest.raises(ls.LiveStoreError, match="no live row"):
        ls.read("b")


def test_put_refuses_unknown_config(env):
    with pytest.raises(ls.LiveStoreError, match="no config"):
        ls.put("nope", {"as_of": "2026-10-01"}, backup=False)


def test_round_trip_and_history_newest_first(env):
    _cfg(env, "a")
    ls.put("a", {"as_of": "2026-10-01", "confidence_score": 50}, backup=False)
    ls.put("a", {"as_of": "2026-10-02", "confidence_score": 55}, backup=False)
    assert ls.read("a")["confidence_score"] == 55
    assert [r["as_of"] for r in ls.history("a", 5)] == ["2026-10-02", "2026-10-01"]


def test_read_raises_when_config_live_is_newer_than_db(env):
    _cfg(env, "a", {"as_of": "2026-10-05"})
    ls.put("a", {"as_of": "2026-10-01"}, backup=False)
    with pytest.raises(ls.LiveStoreError, match="stale"):
        ls.read("a")


def test_import_then_strip_leaves_rest_of_file_identical(env):
    p = _cfg(env, "a", {"as_of": "2026-10-01", "x": 1})
    _cfg(env, "b", {"as_of": "2026-10-01"}, last=True)
    _cfg(env, "c")
    assert ls.import_all() == (3, 0)
    assert ls.import_all() == (0, 3)
    assert sorted(ls.strip_all()) == ["a.json", "b.json"]
    assert "live" not in json.loads(p.read_text())
    assert json.loads(p.read_text()) == {"slug": "a", "watch_level": 1}
    assert ls.read("a") == {"as_of": "2026-10-01", "x": 1}
    assert ls.read("c") == {}


def test_strip_refuses_when_db_copy_differs(env):
    p = _cfg(env, "a", {"as_of": "2026-10-01"})
    ls.put("a", {"as_of": "2026-09-01"}, backup=False)
    before = p.read_text()
    with pytest.raises(ls.LiveStoreError, match="differs"):
        ls.strip_all()
    assert p.read_text() == before


def test_strip_handles_live_written_inline_after_a_comma(env):
    p = env / "a.json"
    p.write_text('{\n  "slug": "a",\n  "x": {\n    "y": 1\n  },    "live": {\n      "as_of": "2026-10-01"\n  },\n  "watch_level": 1\n}\n')
    q = env / "b.json"
    q.write_text('{\n  "slug": "b",\n  "x": 1,    "live": {"as_of": "2026-10-01"}\n}\n')
    ls.import_all()
    assert sorted(ls.strip_all()) == ["a.json", "b.json"]
    assert json.loads(p.read_text()) == {"slug": "a", "x": {"y": 1}, "watch_level": 1}
    assert json.loads(q.read_text()) == {"slug": "b", "x": 1}
