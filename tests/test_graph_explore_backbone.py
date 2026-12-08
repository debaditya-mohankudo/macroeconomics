"""graph_explore.py's `backbone` sub-command and the default file set.

scripts/ is not a package, so the module is loaded by path.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "graph_explore.py"


@pytest.fixture(scope="module")
def ge():
    spec = importlib.util.spec_from_file_location("graph_explore_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _node(nid, label, graph):
    return {"id": nid, "label": label, "category": "external_plug", "external_plug": f"{graph}-domain.json"}


def _edge(a, b, origin, **kw):
    e = {"from": a, "to": b, "relation": "transmits_to", "sign": "+", "confidence": "medium",
         "origin": origin, "mechanism": "m"}
    e.update(kw)
    return e


BB = {
    "nodes": [_node("fed_rate", "Fed rate", "us-macro"), _node("nvda_value", "Nvidia value", "nvidia-growth"),
              _node("amd_value", "AMD value", "amd-growth"), _node("lonely", "Lonely node", "lonely-graph")],
    "edges": [
        _edge("fed_rate", "nvda_value", "derived"),
        _edge("nvda_value", "amd_value", "overlap", relation="shares_drivers_with", sign="±", confidence="low",
              mechanism="nvidia-growth and amd-growth define 32 of the same terms (shared-id count)."),
    ],
}


def test_default_files_exclude_backbone(ge):
    names = {p.name for p in ge.default_files()}
    assert ge.BACKBONE_FILE.name not in names
    assert names  # still loads the real graphs


def test_resolve_prefers_exact_node_then_graph_then_text(ge):
    assert ge.resolve_backbone(BB, "fed_rate") == (["fed_rate"], "node")
    ids, how = ge.resolve_backbone(BB, "nvidia")
    assert ids == ["nvda_value"] and how.startswith("graph")
    ids, how = ge.resolve_backbone(BB, "Lonely")
    assert ids == ["lonely"]
    assert ge.resolve_backbone(BB, "zzzz") == ([], "none")
    assert ge.resolve_backbone(BB, "  ") == ([], "none")


def test_backbone_output_separates_causal_from_overlap(ge, monkeypatch, capsys):
    monkeypatch.setattr(ge, "load_backbone", lambda *a, **k: BB)
    args = ge.build_parser().parse_args(["backbone", "nvda_value"])
    ge.cmd_backbone(None, args)
    out = capsys.readouterr().out
    assert "fed_rate" in out and "--transmits_to/+ [medium, derived]--> (this)" in out
    assert "32 shared terms (no causal claim)" in out
    assert "causal link, hop 1: us-macro" in out
    assert "overlap only (shared vocabulary): amd-growth" in out


def test_backbone_flags_node_without_links(ge, monkeypatch, capsys):
    monkeypatch.setattr(ge, "load_backbone", lambda *a, **k: BB)
    ge.cmd_backbone(None, ge.build_parser().parse_args(["backbone", "lonely"]))
    assert "no backbone links" in capsys.readouterr().out


def test_backbone_depth_two_follows_causal_links_only(ge, monkeypatch, capsys):
    bb = {"nodes": BB["nodes"] + [_node("cpi", "CPI", "fed-signal")],
          "edges": BB["edges"] + [_edge("cpi", "fed_rate", "curated")]}
    monkeypatch.setattr(ge, "load_backbone", lambda *a, **k: bb)
    ge.cmd_backbone(None, ge.build_parser().parse_args(["backbone", "nvda_value", "--depth", "2"]))
    out = capsys.readouterr().out
    assert "hop 2 (causal links only):" in out and "cpi" in out
    assert "amd_value" not in out.split("hop 2")[1]  # overlap edges are not followed


def test_non_backbone_id_reports_owner_graph(ge, monkeypatch, capsys):
    monkeypatch.setattr(ge, "load_backbone", lambda *a, **k: BB)
    monkeypatch.setattr(ge, "source_owners", lambda nid: ["some-company"])
    ge.cmd_backbone(None, ge.build_parser().parse_args(["backbone", "not_a_backbone_id"]))
    assert "not a backbone node; it is defined in: some-company" in capsys.readouterr().out
