"""A stock's company knowledge graph: validate it, and print the drivers a run judges.

    python -m stock_tracker.utils.company_graph status <slug>   # brief and last watch_next, or what to build
    python -m stock_tracker.utils.company_graph check <file>
    python -m stock_tracker.utils.company_graph brief <file>

A graph built during a run (meta.built_by) is held to sourcing: every node whose
definition or metric states a number carries `source` and `as_of`.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

from stock_tracker.utils import home
from stock_tracker.utils import watch_next_store as wns

ROOT = Path(__file__).resolve().parents[2]
MIN_DRIVERS = 5
MIN_SOURCED = 3
STALE_DAYS = 100  # a quarter and a filing lag
TEXT_CHARS = 160


def resolve(graph: str) -> Path:
    path = Path(graph).expanduser()
    return path if path.is_absolute() else ROOT / path


def user_graph_path(slug: str) -> Path:
    return (home.home() or home.REPO_CONFIG_DIR.parent) / "knowledge_graphs" / f"{slug}.json"


def drivers(graph: dict) -> list[tuple[int, str, str, str]]:
    """(hops to the outcome, node id, relation, target id), nearest first, each node once."""
    seen = {n["id"] for n in graph["nodes"] if n.get("category") == "outcome"}
    frontier, out, hop = set(seen), [], 0
    while frontier:
        hop += 1
        found = {}
        for e in graph["edges"]:
            if e["to"] in frontier and e["from"] not in seen:
                found.setdefault(e["from"], (e["relation"], e["to"]))
        out += [(hop, node, rel, to) for node, (rel, to) in found.items()]
        seen |= set(found)
        frontier = set(found)
    return out


def check(graph: dict) -> list[str]:
    meta, nodes, edges = graph.get("meta") or {}, graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return ["`nodes` and `edges` must be lists"]
    errors = [f"meta.{key} missing" for key in ("title", "as_of") if not meta.get(key)]
    for n in nodes:
        missing = [k for k in ("id", "label", "category", "definition") if not n.get(k)]
        if missing:
            errors.append(f"node {n.get('id')!r} lacks {', '.join(missing)}")
    ids = [n.get("id") for n in nodes]
    errors += [f"duplicate node id {i!r}" for i in sorted({i for i in ids if ids.count(i) > 1}, key=str)]
    for e in edges:
        if not e.get("relation") or e.get("from") not in ids or e.get("to") not in ids:
            errors.append(f"edge {e.get('from')!r} -> {e.get('to')!r} lacks a relation or names no node")
    if errors:
        return errors
    if not any(n["category"] == "outcome" for n in nodes):
        errors.append("no node with category `outcome` (the share price or market cap)")
    elif len(drivers(graph)) < MIN_DRIVERS:
        errors.append(f"fewer than {MIN_DRIVERS} nodes lead to the outcome")
    if meta.get("built_by"):
        for n in nodes:
            states_number = n.get("metric") or re.search(r"\d", n["definition"])
            if states_number and not (n.get("source") and n.get("as_of")):
                errors.append(f"node {n['id']!r} states a number without `source` and `as_of`")
        if sum(bool(n.get("source") and n.get("as_of")) for n in nodes) < MIN_SOURCED:
            errors.append(f"fewer than {MIN_SOURCED} nodes carry `source` and `as_of`")
    return errors


def brief(graph: dict, today: date | None = None) -> str:
    meta, nodes = graph["meta"], {n["id"]: n for n in graph["nodes"]}
    as_of = str(meta["as_of"])[:10]
    try:
        age = ((today or date.today()) - date.fromisoformat(as_of)).days
    except ValueError:
        age = None
    stale = f" ({age} days old{': STALE, re-check its figures' if age > STALE_DAYS else ''})" if age is not None else ""
    lines = [f"{meta['title']}", f"as_of {as_of}{stale}", "Drivers within two links of the outcome:"]
    for hop, node, rel, to in drivers(graph):
        if hop > 2:
            break
        n = nodes[node]
        text = " ".join(str(n.get("metric") or n["definition"]).split())[:TEXT_CHARS]
        signal = f" [{n['signal']}]" if n.get("signal") else ""
        lines.append(f"- {node}{signal} {rel} {to}: {text}")
    return "\n".join(lines)


def load(path: Path) -> tuple[dict | None, list[str]]:
    try:
        graph = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, [f"{path}: {e}"]
    return graph, check(graph)


def last_watch_next(graph: str) -> str:
    """The latest stored watch_next in full: wns.brief() drops the tailwind and overhang fields."""
    if not wns.db_path().exists() and not (wns.BACKUP_DIR / wns.BACKUP_NAME).exists():
        return "watch_next: none recorded yet"
    try:
        body = wns.read(Path(graph).name)
    except wns.NoRowError:
        return "watch_next: none recorded yet"
    except wns.WatchNextError as e:
        return f"watch_next: UNREADABLE. {e}"
    return "watch_next (last recorded view):\n" + json.dumps(body, indent=1, ensure_ascii=False)


def status(slug: str) -> str:
    cfg = json.loads((home.config_dir() / f"{slug}.json").read_text())
    named = cfg.get("knowledge_graph")
    if not named:
        return (f"NONE. This config has no `knowledge_graph`. Use a shipped one for this company "
                f"if there is one, else build {user_graph_path(slug)} (Step 3d).")
    graph, errors = load(resolve(named))
    if errors:
        return f"INVALID {named}:\n" + "\n".join(f"- {e}" for e in errors[:10])
    return f"{named}\n{brief(graph)}\n{last_watch_next(named)}"


def main(argv: list[str]) -> int:
    command, target = argv
    if command == "status":
        print(status(target))
        return 0
    graph, errors = load(resolve(target))
    if errors:
        print("\n".join(errors))
        return 1
    print("ok" if command == "check" else brief(graph))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
