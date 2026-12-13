"""The plugin build fails on a moved overlay anchor or a surviving owner reference."""

import json
import re

from scripts.build_plugin import build


def test_build_produces_a_self_contained_plugin(tmp_path):
    out = tmp_path / "plugin"
    build(out)
    manifest = json.loads((out / ".claude-plugin/plugin.json").read_text())
    assert manifest["name"] == "stock-tracker"
    assert "stock-tracker" in manifest["mcpServers"] and not (out / ".mcp.json").exists()
    assert [p.name for p in (out / "stock_tracker/configs").iterdir()] == ["example.json"]
    text = "\n".join(p.read_text() for p in out.rglob("*") if p.suffix in {".md", ".json", ".sh"})
    assert not re.search(r"(?i)\bvault\b|\breminders?\b|market-watch|\bmac stock\b|graph store", text)
    process = json.loads((out / "skills/stock-tracker/stock-tracker-process-domain.json").read_text())
    assert {"step_3d", "gate_has_knowledge_graph"} <= set(process["nodes"])
    graphs = sorted((out / "stock_knowledge_graphs").glob("*.json"))
    assert graphs
    for graph in graphs:  # Step 3d reads meta.title/as_of to match a company and date its figures
        meta = json.loads(graph.read_text())["meta"]
        assert meta["title"] and meta["as_of"], graph.name
