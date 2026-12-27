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
    assert manifest["mcpServers"]["stock-tracker"]["command"] == "python3"  # users may not have uv
    assert 'requires-python = ">=3.12,<3.15"' in (out / "pyproject.toml").read_text()
    assert (out / ".python-version").read_text() == "3.12\n"
    assert [p.name for p in (out / "stock_tracker/configs").iterdir()] == ["example.json"]
    text = "\n".join(p.read_text() for p in out.rglob("*") if p.suffix in {".md", ".json", ".sh"})
    assert not re.search(r"(?i)\bvault\b|\breminders?\b|market-watch|\bmac stock\b|graph store", text)
    assert not re.search(r"\buv run\b|command -v uv", text)
    assert "--hash=sha256:" in (out / "requirements.txt").read_text()  # run.py installs with --require-hashes
    process = json.loads((out / "skills/stock-tracker/stock-tracker-process-domain.json").read_text())
    assert "gated_by" not in process["nodes"]["step_3d"]  # the company graph is part of every run
    assert not [e for e in process["edges"] if e["type"] == "gated_by" and e["from"] == "step_3d"]
    graphs = sorted((out / "stock_knowledge_graphs").glob("*.json"))
    assert graphs
    for graph in graphs:  # Step 3d reads meta.title/as_of to match a company and date its figures
        meta = json.loads(graph.read_text())["meta"]
        assert meta["title"] and meta["as_of"], graph.name
