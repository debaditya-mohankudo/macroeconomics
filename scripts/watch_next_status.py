#!/usr/bin/env python3
"""
Print each ontology/stock_knowledge_graphs graph's watch_next.updated date (from
the SQLite store, stock_tracker/utils/watch_next_store.py)
side-by-side, sorted oldest-first, so you can see at a glance which living
graphs are stale relative to the others -- without merging their watch_next
sections into one file (they stay one-per-graph on purpose; see
merge_graphs.py's --plug-status for reading a specific plug's owner data).

Also flags, for every external_plug node, whether its owner file's
watch_next is NEWER than the file that plugs into it -- i.e. a graph whose
plugged-in numbers may now be behind the source of truth for that node.
This is the "did I forget to refresh X after Y changed" check; run it before
a refresh pass across related graphs (e.g. us-macro, ai-capex-cycle,
ai-capex-bubble, fed-rate-hike-signal) instead of hand-comparing dates.

A graph with no row in the store is left out of both reports and listed at the
end; a missing or stale DB still stops the run.

Usage:
    # default: every ontology/*.json + stock_knowledge_graphs/*.json file
    python3 scripts/watch_next_status.py

    # narrow to specific files
    python3 scripts/watch_next_status.py ontology/us-macro-domain.json ontology/ai-capex-cycle-domain.json

    # only print the plug-staleness flags, skip the date table
    python3 scripts/watch_next_status.py --plugs-only
"""

import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from stock_tracker.utils import watch_next_store  # noqa: E402

DEFAULT_DIRS = [REPO_ROOT / "ontology", REPO_ROOT / "stock_knowledge_graphs"]


def load_graph(path: Path) -> dict | None:
    """The graph with its watch_next attached, or None if the store has no row for it."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("nodes", [])
    # watch_next lives in the SQLite store, not the graph JSON; a missing DB, an
    # unknown graph or a stale DB raises WatchNextError rather than reading {}.
    try:
        data["watch_next"] = watch_next_store.read(path)
    except watch_next_store.NoRowError:
        return None
    return data


def default_files() -> list[Path]:
    files = []
    for d in DEFAULT_DIRS:
        if d.exists():
            files.extend(sorted(d.glob("*.json")))
    return [f for f in files if f.name != "taxonomy.json"]


def watch_date(graph: dict) -> str | None:
    wn = graph.get("watch_next") or {}
    return wn.get("updated") or graph.get("meta", {}).get("as_of")


def days_stale(date_str: str | None) -> int | None:
    if not date_str:
        return None
    try:
        y, m, d = (int(x) for x in date_str.split("-"))
        return (date.today() - date(y, m, d)).days
    except ValueError:
        return None


def resolve_owner(filename: str) -> Path | None:
    for d in DEFAULT_DIRS:
        candidate = d / filename
        if candidate.exists():
            return candidate
    return None


def print_date_table(paths: list[Path], missing: set[str]) -> None:
    rows = []
    for path in paths:
        graph = load_graph(path)
        if graph is None:
            missing.add(path.name)
            continue
        wn = graph.get("watch_next") or {}
        d = watch_date(graph)
        rows.append((d or "9999-99-99", d or "(none)", days_stale(d), path.name, bool(wn)))

    rows.sort(key=lambda r: r[0])
    print(f"{'updated':<12} {'age':>6}  {'has watch_next':<15} file")
    print("-" * 70)
    for _, date_str, age, name, has_wn in rows:
        age_str = f"{age}d" if age is not None else "?"
        wn_str = "yes" if has_wn else "no"
        print(f"{date_str:<12} {age_str:>6}  {wn_str:<15} {name}")


def print_plug_staleness(paths: list[Path], missing: set[str]) -> None:
    print("\n=== external_plug staleness (plugging file vs owner file) ===")
    any_flag = False
    for path in paths:
        graph = load_graph(path)
        if graph is None:
            missing.add(path.name)
            continue
        target_date = watch_date(graph)
        plug_nodes = [n for n in graph.get("nodes", []) if n.get("category") == "external_plug"]
        if not plug_nodes:
            continue

        by_owner: dict[str, list[str]] = defaultdict(list)
        for n in plug_nodes:
            by_owner[n.get("external_plug", "")].append(n["id"])

        for owner_name, node_ids in sorted(by_owner.items()):
            if not owner_name:
                continue
            owner_path = resolve_owner(owner_name)
            if owner_path is None:
                continue
            owner_graph = load_graph(owner_path)
            if owner_graph is None:
                missing.add(owner_path.name)
                continue
            owner_date = watch_date(owner_graph)
            if target_date and owner_date and owner_date > target_date:
                any_flag = True
                print(
                    f"  [{path.name} @ {target_date}] behind [{owner_name} @ {owner_date}] "
                    f"for: {', '.join(sorted(node_ids))}"
                )
    if not any_flag:
        print("  none -- every plugging file is at least as fresh as each plug's owner.")


def print_missing(missing: set[str]) -> None:
    if not missing:
        return
    print("\n=== no watch_next row (not checked above) ===")
    for name in sorted(missing):
        print(f"  {name}")
    print("  record one: uv run python -m stock_tracker.utils.watch_next_store put <graph>.json <file.json>  ({} if none)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path, help="graph JSON files to check (default: all of ontology/ + stock_knowledge_graphs/)")
    parser.add_argument("--plugs-only", action="store_true", help="skip the date table, only print plug-staleness flags")
    args = parser.parse_args()

    paths = args.files or default_files()

    missing: set[str] = set()
    try:
        if not args.plugs_only:
            print_date_table(paths, missing)
        print_plug_staleness(paths, missing)
        print_missing(missing)
    except watch_next_store.WatchNextError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
