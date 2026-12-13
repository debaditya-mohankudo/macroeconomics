"""Every shipped graph passes the check, and a built graph must source every node."""

import json
from datetime import date

import pytest

from stock_tracker.utils import company_graph
from stock_tracker.utils import watch_next_store as wns
from stock_tracker.utils.company_graph import ROOT, brief, check, load

SHIPPED = sorted((ROOT / "stock_knowledge_graphs").glob("*-growth-*-domain.json"))


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.stem)
def test_shipped_graph_passes(path):
    graph, errors = load(path)
    assert not errors
    assert " raises " in brief(graph) or " determines " in brief(graph)


def built():
    fact = {"category": "earnings", "definition": "A driver", "source": "Q2 filing", "as_of": "2026-09-30"}
    nodes = [{"id": f"d{i}", "label": "d", **fact} for i in range(5)]
    nodes.append({**fact, "id": "price", "label": "Price", "category": "outcome", "definition": "Share price"})
    return {"meta": {"title": "Test Co", "as_of": "2026-10-01", "built_by": "stock-tracker"},
            "nodes": nodes, "edges": [{"from": f"d{i}", "to": "price", "relation": "raises"} for i in range(5)]}


def test_built_graph_with_sources_passes():
    assert check(built()) == []


@pytest.mark.parametrize("definition", ["Margin 24%", "Management reports no material impact so far."])
def test_built_graph_refuses_an_unsourced_claim(definition):
    graph = built()
    graph["nodes"][0] = {"id": "d0", "label": "d", "category": "risk", "definition": definition}
    assert check(graph) == ["node 'd0' lacks source, as_of: source it or leave it out"]
    del graph["meta"]["built_by"]  # a shipped graph is not held to this
    assert check(graph) == []


@pytest.mark.parametrize("node, key", [(0, "source"), (0, "as_of"), (-1, "source")])
def test_built_graph_refuses_a_blank_or_missing_field_on_any_node(node, key):
    graph = built()
    graph["nodes"][node][key] = " "
    assert f"lacks {key}:" in check(graph)[0]


def test_dangling_edge_and_thin_graph_are_refused():
    graph = built()
    graph["edges"].append({"from": "nowhere", "to": "price", "relation": "raises"})
    assert "names no node" in check(graph)[0]
    graph = built()
    graph["edges"] = graph["edges"][:2]
    assert "fewer than 5" in check(graph)[0]


def test_brief_marks_an_old_graph_stale():
    assert "STALE" in brief(built(), today=date(2027, 3, 1))
    assert "STALE" not in brief(built(), today=date(2026, 10, 2))


@pytest.fixture
def tracked(tmp_path, monkeypatch):
    """A config naming a user-built graph, with an empty watch_next store."""
    monkeypatch.setenv("WATCH_NEXT_DB", str(tmp_path / "watch_next.db"))
    monkeypatch.setattr(wns, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(company_graph.home, "config_dir", lambda: tmp_path)
    graph = tmp_path / "acme-graph.json"
    graph.write_text(json.dumps(built()))
    (tmp_path / "acme.json").write_text(json.dumps({"knowledge_graph": str(graph)}))
    return graph


def test_status_prints_the_last_watch_next_in_full(tracked):
    assert "watch_next: none recorded yet" in company_graph.status("acme")
    wns.put(tracked.name, {"updated": "2026-12-01", "overhang_overheat_now": "old view"})
    wns.put(tracked.name, {"updated": "2026-12-13", "overhang_overheat_now": "wage rule"})
    out = company_graph.status("acme")
    assert "wage rule" in out and "old view" not in out


def test_status_says_so_when_the_store_is_lost_but_backed_up(tracked):
    wns.put(tracked.name, {"updated": "2026-12-13"})
    wns.db_path().unlink()
    assert "watch_next: UNREADABLE" in company_graph.status("acme")
