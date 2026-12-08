import json
import sys

import pytest

from scripts import watch_next_status as status
from stock_tracker.utils import watch_next_store as wn


@pytest.fixture
def gdir(tmp_path, monkeypatch):
    d = tmp_path / "ontology"
    d.mkdir()
    monkeypatch.setenv("WATCH_NEXT_DB", str(tmp_path / "wn.db"))
    monkeypatch.setattr(wn, "GRAPH_DIRS", [d])
    monkeypatch.setattr(status, "DEFAULT_DIRS", [d])
    return d


def _graph(gdir, name, plug_owner=None):
    nodes = [{"id": "p", "category": "external_plug", "external_plug": plug_owner}] if plug_owner else []
    p = gdir / name
    p.write_text(json.dumps({"meta": {}, "nodes": nodes, "edges": []}))
    return p


def _run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["watch_next_status.py", *args])
    status.main()


@pytest.mark.parametrize("args", [[], ["--plugs-only"]])
def test_graph_without_row_is_listed_and_the_rest_still_checked(gdir, monkeypatch, capsys, args):
    _graph(gdir, "owner.json")
    _graph(gdir, "behind.json", plug_owner="owner.json")
    _graph(gdir, "norow.json")
    _graph(gdir, "plugs_norow.json", plug_owner="norow.json")
    wn.put("owner.json", {"updated": "2026-10-02"}, backup=False)
    wn.put("behind.json", {"updated": "2026-10-01"}, backup=False)
    wn.put("plugs_norow.json", {"updated": "2026-10-01"}, backup=False)

    _run(monkeypatch, *args)

    report, missing = capsys.readouterr().out.split("=== no watch_next row")
    assert "[behind.json @ 2026-10-01] behind [owner.json @ 2026-10-02]" in report
    assert missing.count("  norow.json") == 1


def test_missing_db_still_stops_the_run(gdir, monkeypatch):
    _graph(gdir, "a.json")
    with pytest.raises(SystemExit, match="not found"):
        _run(monkeypatch)
