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


# --- patch writes and partial reads -----------------------------------------

def _dxy(gdir):
    (gdir / "d.json").write_text(json.dumps({"nodes": [{"id": i} for i in ("eur", "jpy", "cot", "new")]}))
    body = {"updated": "2026-12-01", "as_of": "12-01", "regime": "r1",
            "net_read": {"nodes": {"eur": "e1", "jpy": "j1", "cot": "c1"}, "verdict": "v1"},
            "flags": {"eur": "f1", "cot": "f2"}, "next": {"2026-12-02": "x"},
            "events": [{"date": f"2026-11-{d}", "event": str(d)} for d in range(30, 20, -1)]}
    return body, wn.put("d.json", body, backup=False)


def _patch(**kw):
    return {"updated": "2026-12-02", "as_of": "12-02", "checked": [], **kw}


def test_patch_stores_a_complete_body_and_leaves_the_base_row_alone(env):
    old, row = _dxy(env)
    r = wn.put_patch("d.json", _patch(
        checked=["jpy"], next={"2026-12-05": "y"}, net_read={"nodes": {"eur": "e2"}},
        flags={"eur": None, "jpy": "f3"}, events=[{"date": "2026-12-02", "event": "n"}]),
        base=row, backup=False)
    new = wn.read("d.json")
    assert new["net_read"] == {"nodes": {"eur": "e2", "jpy": "j1", "cot": "c1"}, "verdict": "v1"}
    assert new["flags"] == {"cot": "f2", "jpy": "f3"}
    assert new["next"] == {"2026-12-05": "y"}  # replaced whole, so no stale dates pile up
    assert new["regime"] == "r1" and r["carried"] == ["regime"]
    assert "checked" not in new
    assert [e["event"] for e in new["events"]] == ["n", "30", "29", "28", "27"]
    assert wn.history("d.json", 2)[1]["body"] == old


def test_patch_tells_a_skipped_node_from_a_checked_one(env):
    _dxy(env)
    r = wn.put_patch("d.json", _patch(checked=["jpy"], net_read={"nodes": {"eur": "e2"}}), backup=False)
    assert r["unchecked"] == {"cot": {"set": "2026-12-01", "checked": "2026-12-01"}}
    m = wn.node_meta("d.json")
    assert m["eur"] == {"set": "2026-12-02", "checked": "2026-12-02"}
    assert m["jpy"] == {"set": "2026-12-01", "checked": "2026-12-02"}
    wn.put_patch("d.json", _patch(updated="2026-12-03", checked=["cot", "eur", "jpy"]), backup=False)
    assert wn.skipped_nodes(wn.node_meta("d.json")) == {}


@pytest.mark.parametrize("patch, base, msg", [
    ({"updated": "u", "as_of": "a"}, None, "checked"),
    ({"updated": "u", "checked": []}, None, "must send as_of"),
    (_patch(net_read={"nodes": {"typo": "x"}}), None, "not nodes of"),
    (_patch(checked=["new"]), None, "no read in the body"),
    (_patch(), 999, "another run wrote"),
])
def test_bad_patch_writes_nothing(env, patch, base, msg):
    _dxy(env)
    with pytest.raises(wn.WatchNextError, match=msg):
        wn.put_patch("d.json", patch, base=base, backup=False)
    assert len(wn.history("d.json", 9)) == 1


def test_patch_needs_a_row_and_accepts_a_body_without_nodes(env):
    with pytest.raises(wn.NoRowError):
        wn.put_patch("a.json", {"checked": []}, backup=False)
    wn.put("a.json", {"updated": "u1", "net_read": "prose"}, backup=False)
    wn.put_patch("a.json", {"updated": "u2", "checked": []}, backup=False)
    assert wn.read("a.json") == {"updated": "u2", "net_read": "prose"}
    assert wn.node_meta("a.json") == {}


def test_full_put_is_stored_verbatim_with_no_event_cap_or_skip_marks(env):
    body, _ = _dxy(env)
    body = {**body, "updated": "2026-12-04"}
    wn.put("d.json", body, backup=False)
    assert wn.read("d.json") == body
    assert wn.node_meta("d.json")["eur"] == {"set": "2026-12-01", "checked": "2026-12-01"}


def test_partial_reads(env):
    _, row = _dxy(env)
    wn.put_patch("d.json", _patch(net_read={"nodes": {"eur": "e2"}}, flags={"cot": None},
                                  events=[{"date": "2026-12-02", "event": "n"}]), backup=False)
    assert wn.pick("d.json", ["regime", "net_read.nodes.eur"]) == {
        "_row": row + 1, "regime": "r1", "net_read.nodes.eur": "e2"}
    with pytest.raises(wn.WatchNextError, match="no `nope`"):
        wn.pick("d.json", ["nope"])
    assert wn.since("d.json", row) == {
        "_row": row + 1, "_since": row, "updated": "2026-12-02", "as_of": "12-02",
        "net_read": {"nodes": {"eur": "e2"}}, "flags": {},
        "events": [{"date": "2026-12-02", "event": "n"}], "_removed": ["flags.cot"]}
    with pytest.raises(wn.WatchNextError, match="not a row"):
        wn.since("d.json", 999)
    assert [(h["row"], h["read"]) for h in wn.node_history("d.json", "eur")] == [(row + 1, "e2"), (row, "e1")]
    assert len(wn.node_history("d.json", "jpy")) == 1


def test_old_db_gains_node_meta_and_set_dates_survive_prune(env, tmp_path):
    import sqlite3
    (tmp_path / "backup").mkdir()
    con = sqlite3.connect(tmp_path / "wn.db")
    con.execute("CREATE TABLE watch_next (id INTEGER PRIMARY KEY AUTOINCREMENT, graph TEXT NOT NULL,"
                " updated TEXT, recorded_at TEXT NOT NULL, body TEXT NOT NULL)")
    for day, eur in (("2026-01-01", "e1"), ("2026-01-02", "e1"), ("2026-01-03", "e2")):
        con.execute("INSERT INTO watch_next(graph, updated, recorded_at, body) VALUES ('d.json',?,?,?)",
                    (day, day + "T00:00:00+00:00",
                     json.dumps({"updated": day, "net_read": {"nodes": {"eur": eur, "jpy": "j"}}})))
    con.commit(); con.close()
    assert wn.node_meta("d.json")["jpy"]["set"] == "2026-01-01"
    for day in ("2026-12-01", "2026-12-02"):
        wn.put_patch("d.json", {"updated": day, "checked": ["eur"]}, backup=False)
    wn.prune(30, apply=True)
    assert len(wn.history("d.json", 9)) == 2
    m = wn.node_meta("d.json")
    assert m["eur"] == {"set": "2026-01-03", "checked": "2026-12-02"}
    assert m["jpy"] == {"set": "2026-01-01", "checked": "2026-01-01", "skipped": True}
    (tmp_path / "wn.db").unlink()
    wn.restore()
    assert wn.node_meta("d.json") == m
