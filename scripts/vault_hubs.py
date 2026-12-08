"""Check the Obsidian vault's Market/ hub notes against the repo's graphs.

The hubs (``Market/INDEX.md`` and one note per graph domain) are hand-written.
This script does not rewrite them; it reports where they have drifted from
what is on disk:

* a backticked ``ontology/...``/``stock_knowledge_graphs/...`` path (or a bare
  ``*-domain.json`` / ``*-evidence.json`` name) that no longer resolves to a file;
* a graph file under ``ontology/`` or ``stock_knowledge_graphs/`` that no hub
  mentions (company graphs are reachable through a tracker's sector hub, so only
  ``ontology/`` and sector graphs are required);
* a ``[[wikilink]]`` in a hub that matches no note in the vault;
* a ``Stocks/**/<name>_tracker.md`` that no hub links.

Exit status is 1 when anything is reported, so it can gate a commit.

    uv run python scripts/vault_hubs.py            # check
    VAULT=/path/to/vault uv run python scripts/vault_hubs.py
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VAULT = Path(
    os.environ.get(
        "VAULT",
        Path.home() / "Library/Mobile Documents/iCloud~md~obsidian/Documents",
    )
)
GRAPH_DIRS = ("ontology", "stock_knowledge_graphs")
# Folders with no sector graph, so their trackers need not be linked from a hub.
UNHUBBED_TRACKER_DIRS = {"Other-India", "Power-Capital-Goods"}

BACKTICK = re.compile(r"`([^`]+)`")
WIKILINK = re.compile(r"\[\[([^\]|#]+)")
GRAPH_NAME = re.compile(r"[\w.-]+-(?:domain|evidence)\.json$")


def hub_files() -> list[Path]:
    return sorted((VAULT / "Market").rglob("*.md"))


def is_hub(path: Path) -> bool:
    """Hubs are the INDEX plus notes directly under the domain folders; the
    Crisis Reference subtree and dated run notes are reference material."""
    rel = path.relative_to(VAULT / "Market")
    if "2008 Economic Crisis" in rel.parts:
        return False
    return not re.search(r"_\d{4}-\d{2}-\d{2}\.md$", path.name)


def vault_stems() -> set[str]:
    stems: set[str] = set()
    for root, dirs, files in os.walk(VAULT):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        stems.update(f[:-3] for f in files if f.endswith(".md"))
    return stems


def main() -> int:
    if not (VAULT / "Market").is_dir():
        print(f"no Market/ under vault {VAULT}", file=sys.stderr)
        return 2

    graph_files = {
        f"{d}/{p.name}": p
        for d in GRAPH_DIRS
        for p in (REPO / d).glob("*.json")
        if GRAPH_NAME.search(p.name)
    }
    by_name = {rel.split("/", 1)[1]: rel for rel in graph_files}

    problems: list[str] = []
    mentioned: set[str] = set()
    linked: set[str] = set()
    stems = vault_stems()

    for hub in filter(is_hub, hub_files()):
        label = hub.relative_to(VAULT).as_posix()
        text = hub.read_text(encoding="utf-8")
        for span in BACKTICK.findall(text):
            if not GRAPH_NAME.search(span):
                continue
            rel = span if "/" in span else by_name.get(span, span)
            if rel in graph_files:
                mentioned.add(rel)
            else:
                problems.append(f"{label}: graph not found: {span}")
        for target in WIKILINK.findall(text):
            target = target.strip()
            linked.add(target)
            if target not in stems:
                problems.append(f"{label}: unresolved link [[{target}]]")

    for rel in sorted(graph_files):
        needed = rel.endswith("-domain.json") and (
            rel.startswith("ontology/") or "sector-signal" in rel
        )
        if needed and rel not in mentioned:
            problems.append(f"no hub mentions {rel}")

    for tracker in sorted((VAULT / "Stocks").rglob("*_tracker.md")):
        if tracker.parent.name in UNHUBBED_TRACKER_DIRS:
            continue
        if tracker.stem not in linked:
            problems.append(
                f"no hub links [[{tracker.stem}]] ({tracker.relative_to(VAULT).parent})"
            )

    for line in problems:
        print(line)
    print(f"{len(problems)} problem(s)" if problems else "hubs in sync")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
