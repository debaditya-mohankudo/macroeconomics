"""graph_explore.py's merge: owner definitions, interval signs and parallel
relations must not depend on file load order.

scripts/ is not a package, so the module is loaded by path.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "graph_explore.py"


@pytest.fixture(scope="module")
def ge():
    spec = importlib.util.spec_from_file_location("graph_explore_merge_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write(path: Path, nodes, edges) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"nodes": nodes, "edges": edges}), encoding="utf-8")
    return path


def _n(nid, label, category="driver", **kw):
    return {"id": nid, "label": label, "category": category, "definition": f"{label} def", **kw}


def _e(a, b, sign="+", relation="drives", confidence="high", **kw):
    return {"from": a, "to": b, "sign": sign, "relation": relation, "confidence": confidence,
            "mechanism": "m", **kw}


def test_interval_mapping_and_product(ge):
    assert ge.edge_interval("+", "high") == ge.CONFIDENCE_BANDS["high"]
    lo, hi = ge.edge_interval("-", "medium")
    assert hi < 0 and (-hi, -lo) == ge.CONFIDENCE_BANDS["medium"]
    assert ge.edge_interval("+", "") == ge.edge_interval("+", "low")
    lo, hi = ge.edge_interval("±", "high")
    assert lo == -hi
    # - * - is +, + * ± spans zero
    assert ge.interval_sign(ge.interval_mul(ge.edge_interval("-", "high"), ge.edge_interval("-", "low"))) == "+"
    assert ge.interval_sign(ge.interval_mul(ge.edge_interval("+", "high"), ge.edge_interval("±", "low"))) == "±"


def test_single_source_signs_match_product_rule(ge, tmp_path):
    f = _write(tmp_path / "stock_knowledge_graphs" / "a-domain.json",
               [_n(x, x) for x in "abcd"],
               [_e("a", "b", "-"), _e("b", "c", "-", confidence="low"), _e("c", "d", "+", confidence="medium")])
    g = ge.load_into_graph([f])
    assert ge.path_sign(g, ["a", "b", "c", "d"]) == "+"
    assert ge.path_sign(g, ["a", "b"]) == "-"


def test_pm_edge_makes_path_ambiguous(ge, tmp_path):
    f = _write(tmp_path / "stock_knowledge_graphs" / "a-domain.json",
               [_n(x, x) for x in "abc"], [_e("a", "b"), _e("b", "c", "±")])
    assert ge.path_sign(ge.load_into_graph([f]), ["a", "b", "c"]) == "±"


def test_conflicting_sources_give_pm_and_are_named(ge, tmp_path, capsys):
    f1 = _write(tmp_path / "stock_knowledge_graphs" / "aaa-domain.json",
                [_n(x, x) for x in "abc"], [_e("a", "b", "+"), _e("b", "c", "+")])
    f2 = _write(tmp_path / "stock_knowledge_graphs" / "zzz-domain.json",
                [_n("a", "a"), _n("b", "b")], [_e("a", "b", "-")])
    for order in ([f1, f2], [f2, f1]):
        g = ge.load_into_graph(order)
        assert g["a"]["b"]["sign"] == "±"
        assert g["a"]["b"]["conflict"] == [("aaa-domain.json", "+"), ("zzz-domain.json", "-")]
        assert ge.path_sign(g, ["a", "b", "c"]) == "±"
        assert ge.path_conflicts(g, ["a", "b", "c"]) == ["a -> b: aaa-domain.json +, zzz-domain.json -"]
    ns = type("A", (), {"source": "a", "target": "c", "cutoff": 3, "max": 5})()
    ge.cmd_paths(g, ns)
    out = capsys.readouterr().out
    assert "conflicting signs: a -> b" in out and "zzz-domain.json" in out


def test_every_relation_between_two_nodes_is_kept(ge, tmp_path, capsys):
    f1 = _write(tmp_path / "stock_knowledge_graphs" / "aaa-domain.json",
                [_n("a", "a"), _n("b", "b")], [_e("a", "b", relation="drives")])
    f2 = _write(tmp_path / "stock_knowledge_graphs" / "zzz-domain.json",
                [_n("a", "a"), _n("b", "b")], [_e("a", "b", relation="constrains")])
    g = ge.load_into_graph([f2, f1])
    assert {e["relation"] for e in g["a"]["b"]["edges"]} == {"drives", "constrains"}
    assert g["a"]["b"]["conflict"] == []  # same sign: agreement
    ge.cmd_neighbors(g, type("A", (), {"node": "a"})())
    out = capsys.readouterr().out
    assert "--drives/+-->" in out and "--constrains/+-->" in out


def test_stub_names_owner_whatever_the_order(ge, tmp_path):
    # importer loads first alphabetically and holds a stub; two natives exist,
    # the stub's external_plug picks the company graph over the ontology one.
    stub = _write(tmp_path / "stock_knowledge_graphs" / "aaa-domain.json",
                  [_n("x", "stub x", "external_plug", external_plug="owner-domain.json")], [])
    owner = _write(tmp_path / "stock_knowledge_graphs" / "owner-domain.json", [_n("x", "owner x")], [])
    other = _write(tmp_path / "ontology" / "other-domain.json", [_n("x", "ontology x")], [])
    for order in ([stub, owner, other], [other, owner, stub], [owner, stub, other]):
        node = ge.load_into_graph(order).nodes["x"]
        assert node["label"] == "owner x" and node["category"] == "driver"


def test_precedence_fallback_without_naming_stub(ge, tmp_path):
    company = _write(tmp_path / "stock_knowledge_graphs" / "acme-domain.json", [_n("x", "company x")], [])
    sector = _write(tmp_path / "stock_knowledge_graphs" / "it-sector-signal-domain.json", [_n("x", "sector x")], [])
    acct = _write(tmp_path / "stock_knowledge_graphs" / "accounting-fundamentals-domain.json", [_n("x", "acct x")], [])
    onto = _write(tmp_path / "ontology" / "zz-domain.json", [_n("x", "onto x")], [])
    assert ge.load_into_graph([company, sector, acct, onto]).nodes["x"]["label"] == "onto x"
    assert ge.load_into_graph([company, sector, acct]).nodes["x"]["label"] == "acct x"
    assert ge.load_into_graph([company, sector]).nodes["x"]["label"] == "sector x"


def test_stub_used_only_without_native(ge, tmp_path):
    stub = _write(tmp_path / "stock_knowledge_graphs" / "aaa-domain.json",
                  [_n("x", "stub x", "external_plug", external_plug="missing-domain.json")], [])
    assert ge.load_into_graph([stub]).nodes["x"]["label"] == "stub x"


def test_edge_first_node_picks_up_later_definition(ge, tmp_path):
    f1 = _write(tmp_path / "stock_knowledge_graphs" / "aaa-domain.json", [_n("a", "a")], [_e("a", "y")])
    f2 = _write(tmp_path / "stock_knowledge_graphs" / "zzz-domain.json", [_n("y", "why")], [])
    node = ge.load_into_graph([f1, f2]).nodes["y"]
    assert node["label"] == "why" and not node.get("dangling")
    assert ge.load_into_graph([f1]).nodes["y"]["dangling"] is True


def test_source_owners_skips_malformed_file(ge, tmp_path, monkeypatch):
    bad = tmp_path / "bad-domain.json"
    bad.write_text("{not json", encoding="utf-8")
    good = _write(tmp_path / "good-domain.json", [_n("x", "x")], [])
    monkeypatch.setattr(ge, "default_files", lambda: [bad, good])
    assert ge.source_owners("x") == ["good"]


def test_real_corpus_no_stub_over_native(ge):
    g = ge.load_into_graph(ge.default_files())
    offenders = []
    for nid, d in g.nodes(data=True):
        if d["category"] == "external_plug" and len(d["source_graphs"]) > 1:
            offenders.append(nid)
    # a stub may remain only when no loaded file defines the id natively
    for nid in offenders:
        for f in ge.default_files():
            data = json.loads(f.read_text(encoding="utf-8"))
            assert not any(n["id"] == nid and n.get("category") != "external_plug"
                           for n in data.get("nodes", [])), nid
