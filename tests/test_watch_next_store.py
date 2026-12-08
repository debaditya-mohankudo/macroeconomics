import json

import pytest

from stock_tracker.utils import watch_next_store as wn


@pytest.fixture
def env(tmp_path, monkeypatch):
    gdir = tmp_path / "ontology"
    gdir.mkdir()
    monkeypatch.setenv("WATCH_NEXT_DB", str(tmp_path / "wn.db"))
    monkeypatch.setattr(wn, "GRAPH_DIRS", [gdir])
    monkeypatch.setattr(wn, "BACKUP_DIR", tmp_path / "backup")
    return gdir


def _graph(gdir, name, body=None, last=False):
    wn_txt = "" if body is None else f'  "watch_next": {json.dumps(body, indent=2)}'
    if body is None:
        text = '{\n  "meta": {"a": 1},\n  "nodes": [],\n  "edges": []\n}\n'
    elif last:
        text = '{\n  "meta": {"a": 1},\n  "nodes": [],\n  "edges": [],\n\n' + wn_txt + '\n}\n'
    else:
        text = '{\n  "meta": {"a": 1},\n\n' + wn_txt + ',\n\n  "nodes": [],\n  "edges": []\n}\n'
    p = gdir / name
    p.write_text(text)
    return p


def test_missing_db_is_an_error_not_empty(env):
    with pytest.raises(wn.WatchNextError, match="not found"):
        wn.read("x.json")


def test_unknown_graph_is_an_error_not_empty(env):
    wn.put("a.json", {"updated": "2026-10-01"}, backup=False)
    with pytest.raises(wn.WatchNextError, match="no watch_next row"):
        wn.read("b.json")


def test_put_is_append_only_and_history_is_dated(env):
    wn.put("a.json", {"updated": "2026-10-01", "v": 1}, backup=False)
    wn.put("a.json", {"updated": "2026-10-02", "v": 2}, backup=False)
    assert wn.read("a.json")["v"] == 2
    assert [r["updated"] for r in wn.history("a.json", 5)] == ["2026-10-02", "2026-10-01"]


def test_json_newer_than_db_is_stale_error(env):
    p = _graph(env, "a.json", {"updated": "2026-10-09"})
    wn.put("a.json", {"updated": "2026-10-01"}, backup=False)
    with pytest.raises(wn.WatchNextError, match="stale"):
        wn.read(p)


@pytest.mark.parametrize("last", [False, True])
def test_import_then_strip_removes_only_watch_next(env, last):
    p = _graph(env, "a.json", {"updated": "2026-10-01", "s": "br}ace, \"q\""}, last=last)
    _graph(env, "b.json")  # no watch_next
    before = json.loads(p.read_text())
    wn.import_all()
    assert wn.read("b.json") == {}  # known graph with none: a row, not a missing one
    assert wn.strip_all() == ["a.json"]
    after = json.loads(p.read_text())
    before.pop("watch_next")
    assert after == before
    assert wn.read(p)["s"] == 'br}ace, "q"'


def test_strip_refuses_without_identical_db_copy(env):
    p = _graph(env, "a.json", {"updated": "2026-10-01"})
    wn.put("a.json", {"updated": "2026-10-01", "different": True}, backup=False)
    text = p.read_text()
    with pytest.raises(wn.WatchNextError, match="differs"):
        wn.strip_all()
    assert p.read_text() == text


def test_backup_and_restore_roundtrip(env, tmp_path):
    (tmp_path / "backup").mkdir()
    wn.put("a.json", {"updated": "2026-10-01"})
    (tmp_path / "wn.db").unlink()
    with pytest.raises(wn.WatchNextError):
        wn.read("a.json")
    wn.restore()
    assert wn.read("a.json")["updated"] == "2026-10-01"


def test_bare_slug_resolves_to_existing_graph_file(env):
    _graph(env, "a-domain.json")
    wn.put("a-domain.json", {"updated": "2026-10-01", "v": 1}, backup=False)
    assert wn.graph_name("a-domain") == "a-domain.json"
    assert wn.read("a-domain")["v"] == 1
    assert wn.history("a-domain", 1)[0]["updated"] == "2026-10-01"


def test_bare_slug_without_graph_file_is_an_error(env):
    wn.put("a.json", {"updated": "2026-10-01"}, backup=False)
    with pytest.raises(wn.WatchNextError, match="no graph file a-typo.json"):
        wn.read("a-typo")


def test_prune_drops_old_rows_but_keeps_newest_two_per_graph(env):
    from datetime import datetime, timezone
    wn.BACKUP_DIR.mkdir()
    for g in ("a.json", "b.json"):
        for i in range(4):
            wn.put(g, {"updated": f"r{i}"}, backup=False)
    con = wn._connect()
    with con:  # age every row to 200 days, except a.json's newest, which stays recent
        con.execute("UPDATE watch_next SET recorded_at='2026-01-01T00:00:00+00:00'")
        con.execute("UPDATE watch_next SET recorded_at='2026-11-01T00:00:00+00:00' WHERE id=4")
    con.close()
    now = datetime(2026, 11, 3, tzinfo=timezone.utc)
    assert wn.prune(90, now=now)[0] == 4  # 2 old rows per graph
    assert len(wn.history("a.json", 10)) == 4  # dry run deleted nothing
    n, _ = wn.prune(90, apply=True, now=now)
    assert n == 4
    assert [r["updated"] for r in wn.history("a.json", 10)] == ["r3", "r2"]
    assert [r["updated"] for r in wn.history("b.json", 10)] == ["r3", "r2"]


# --- brief: the compact pre-flight read -----------------------------------

def _body():
    return {
        "updated": "2026-11-05",
        "vault": "Market/x.md",
        "regime": {"lean": "buy", "2026-11-03": "a", "2026-11-04": "b", "2026-11-05": "c"},
        "net_read": {"nodes": {"n1": {"read": "x" * 500, "source": "s"}, "n2": "short"},
                     "verdict": "v"},
        "triggers": [{"watch": f"t{i}"} for i in range(20)],
        "flags": ["f"],
        "would_confirm_up": ["w"],
        "source": "long source prose",
        "investor_matrix": {"big": 1},
    }


def test_brief_keeps_current_read_open_tests_and_flags():
    b = wn.brief(_body())
    assert b["updated"] == "2026-11-05" and b["vault"] == "Market/x.md"
    assert b["net_read"]["verdict"] == "v"
    assert b["net_read"]["nodes"]["n2"] == "short"
    assert b["flags"] == ["f"] and b["would_confirm_up"] == ["w"]
    assert b["regime"]["lean"] == "buy"


def test_brief_never_drops_silently():
    b = wn.brief(_body())
    om = b["_omitted"]
    assert om["keys"] == ["investor_matrix", "source"]
    assert "2026-11-03" not in b["regime"] and set(b["regime"]) >= {"2026-11-04", "2026-11-05"}
    assert "1 older dated" in om["regime"]
    assert len(b["triggers"]) == 20 and "triggers" not in om  # open tests are never dropped
    assert len(b["net_read"]["nodes"]["n1"]) == wn.BRIEF_NODE + 1  # read text, capped, with ellipsis


def test_brief_trims_dated_list_history_but_keeps_undated_tests():
    """A '[12-06 ...]' list item is a per-day log entry (the card forbids that
    history in flags); only the newest BRIEF_DATES dates survive, and undated
    open tests are all kept."""
    flags = ["[12-06 18:00 IST] a", "[12-05] b", "[2026-12-04] c", "[12-04] d", "[11-11] e", "open test"]
    b = wn.brief({"updated": "d", "flags": flags})
    assert b["flags"] == ["[12-06 18:00 IST] a", "[12-05] b", "open test"]
    assert "3 older dated items" in b["_omitted"]["flags"]


def test_brief_trims_underscore_dated_flag_keys_by_date():
    """Runs wrote day logs as flag keys like 'run_2026_10_10' or
    'run_gaps_2026_11_25'; the brief must treat them as dated history (sorted
    by the date, not the prefix) and keep undated caveat keys."""
    flags = {"breadth": "no series", "run_2026_10_10": "a", "falsifier_ticks_2026_10_13": "b",
             "2026-10-21_data": "c", "run_gaps_2026_11_25": "d", "pass_scope_2026_11_02": "e",
             "etf_nav_11_06": "no year: kept"}
    b = wn.brief({"flags": flags})
    assert set(b["flags"]) == {"breadth", "etf_nav_11_06", "run_gaps_2026_11_25", "pass_scope_2026_11_02"}
    assert b["_omitted"]["flags"] == "3 older dated entries (2026-10-10..2026-10-21)"


def test_brief_dated_items_sort_across_new_year(monkeypatch):
    class D(wn._date):
        @classmethod
        def today(cls):
            return wn._date(2027, 1, 3)
    monkeypatch.setattr(wn, "_date", D)
    b = wn.brief({"flags": ["[12-30] old", "[01-02] new", "[12-31] mid"]})
    assert b["flags"] == ["[01-02] new", "[12-31] mid"]


def test_brief_does_not_mutate_and_full_read_unchanged(env):
    body = _body()
    wn.put("a.json", body, backup=False)
    wn.brief(wn.read("a.json"))
    assert wn.read("a.json") == body


def test_brief_of_small_body_has_no_omitted():
    assert wn.brief({"updated": "d", "flags": []}) == {"updated": "d", "flags": []}
