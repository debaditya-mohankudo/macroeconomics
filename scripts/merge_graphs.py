#!/usr/bin/env python3
"""
Merge two or more ontology/stock_knowledge_graphs JSON files (the
meta/relation_types/nodes/edges schema shared across ontology/*.json and
stock_knowledge_graphs/*.json) into one combined graph, so an LLM or a
human can trace edges across files instead of cross-referencing text
notes like "fundamental_accounting_value is imported from
stock_knowledge_graphs/accounting-fundamentals-domain.json" by hand.

Nodes are deduped by id across files: a node appearing in more than one file keeps every source's
label/definition under "variants" and the union of their source_graphs.
Edges are the union of every input file's edges, each tagged with the
file it came from. This is a read-only reference tool -- it does not
modify the input files.

Usage:
    # write a combined graph to a file
    python3 scripts/merge_graphs.py file1.json file2.json ... -o combined.json

    # validate only (no output file) -- checks every edge endpoint
    # resolves to a node id and every relation is defined, plus every
    # input graph's conformance to ontology/taxonomy.json (see
    # validate_taxonomy)
    python3 scripts/merge_graphs.py file1.json file2.json ... --validate

    # print every edge touching a node, across all input files
    python3 scripts/merge_graphs.py file1.json file2.json ... --trace some_node_id

    # find the shortest directed edge-path between two nodes, across files
    python3 scripts/merge_graphs.py file1.json file2.json ... --path from_id to_id

    # cross-graph coupling report: plugs and touching edges per
    # importer -> owner pair, two-way pairs, broken plugs
    python3 scripts/merge_graphs.py ontology/*.json stock_knowledge_graphs/*.json --links

    # before refreshing a living graph's watch_next: for each external_plug
    # node in the target file, find its owner file and print the owner's
    # watch_next date plus any text mentioning that node id -- so a refresh
    # reads the owner's already-dated research instead of re-deriving it
    # with a fresh web search
    python3 scripts/merge_graphs.py ontology/some-graph.json --plug-status
"""

import argparse
import json
import sqlite3
import sys
from collections import defaultdict, deque
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
DEFAULT_TAXONOMY = REPO_ROOT / "ontology" / "taxonomy.json"
PLUG_SEARCH_DIRS = [REPO_ROOT / "ontology", REPO_ROOT / "stock_knowledge_graphs"]
VALID_SIGNS = {"+", "-", "±"}


def load_graph(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    for key in ("nodes", "edges", "relation_types"):
        data.setdefault(key, [] if key != "relation_types" else {})
    return data


def merge_graphs(paths: list[Path]) -> dict:
    merged_nodes: dict[str, dict] = {}
    merged_edges: list[dict] = []
    merged_relation_types: dict[str, str] = {}
    relation_type_conflicts: dict[str, set[str]] = defaultdict(set)
    source_names = [p.name for p in paths]

    for path in paths:
        graph = load_graph(path)
        source = path.name

        for rel, desc in graph["relation_types"].items():
            if rel in merged_relation_types and merged_relation_types[rel] != desc:
                relation_type_conflicts[rel].add(merged_relation_types[rel])
                relation_type_conflicts[rel].add(desc)
            merged_relation_types.setdefault(rel, desc)

        for node in graph["nodes"]:
            node_id = node["id"]
            entry = {
                "source_graph": source,
                "label": node.get("label", ""),
                "category": node.get("category", ""),
                "proxy": node.get("proxy", ""),
                "definition": node.get("definition", ""),
            }
            if node_id not in merged_nodes:
                merged_nodes[node_id] = {
                    "id": node_id,
                    "label": node.get("label", ""),
                    "category": node.get("category", ""),
                    "proxy": node.get("proxy", ""),
                    "definition": node.get("definition", ""),
                    "source_graphs": [source],
                }
            else:
                existing = merged_nodes[node_id]
                if source not in existing["source_graphs"]:
                    existing["source_graphs"].append(source)
                if "variants" not in existing:
                    existing["variants"] = [
                        {
                            "source_graph": existing["source_graphs"][0],
                            "label": existing["label"],
                            "category": existing["category"],
                            "proxy": existing["proxy"],
                            "definition": existing["definition"],
                        }
                    ]
                if not any(v["source_graph"] == source for v in existing["variants"]):
                    existing["variants"].append(entry)

        for edge in graph["edges"]:
            merged_edges.append({**edge, "source_graph": source})

    combined = {
        "meta": {
            "title": "Merged ontology graph",
            "source_graphs": source_names,
            "total_nodes": len(merged_nodes),
            "total_edges": len(merged_edges),
        },
        "relation_types": merged_relation_types,
        "nodes": list(merged_nodes.values()),
        "edges": merged_edges,
    }
    if relation_type_conflicts:
        combined["meta"]["relation_type_conflicts"] = {
            rel: sorted(descs) for rel, descs in relation_type_conflicts.items()
        }
    return combined


def validate(graph: dict) -> list[str]:
    problems = []
    node_ids = {n["id"] for n in graph["nodes"]}
    relation_types = set(graph["relation_types"].keys())

    for edge in graph["edges"]:
        src = edge.get("source_graph", "?")
        if edge["from"] not in node_ids:
            problems.append(f"[{src}] edge references undefined node id (from): {edge['from']}")
        if edge["to"] not in node_ids:
            problems.append(f"[{src}] edge references undefined node id (to): {edge['to']}")
        if edge["relation"] not in relation_types:
            problems.append(
                f"[{src}] edge uses undefined relation type '{edge['relation']}' "
                f"({edge['from']} -> {edge['to']})"
            )

    for node_id, count in _duplicate_node_id_counts(graph).items():
        if count > 1:
            pass  # expected: same id appearing in >1 source file is a deliberate cross-graph plug

    return problems


def validate_taxonomy(paths: list[Path], taxonomy_path: Path) -> list[str]:
    """Taxonomy conformance for every input graph file (ontology/ and
    stock_knowledge_graphs/ share one canonical taxonomy).

    Checks: every declared relation exists in the taxonomy with its exact
    wording and is used by at least one edge; every node category is a
    canonical one; edge signs are +, - or ±; a node id defined natively
    (not as external_plug) in several files has one category everywhere;
    every external_plug node carries an `external_plug` field naming its
    source *-domain.json file, and when that source is among the inputs it
    must natively define the id.
    """
    taxonomy = load_graph(taxonomy_path)
    canonical_relations = taxonomy["relation_types"]
    canonical_categories = taxonomy.get("node_categories", {})
    graphs = {p.name: load_graph(p) for p in paths if p.resolve() != taxonomy_path.resolve()}

    problems = []
    native_categories: dict[str, dict[str, str]] = defaultdict(dict)
    for name, graph in graphs.items():
        used = {e["relation"] for e in graph["edges"]}
        for rel, desc in graph["relation_types"].items():
            if rel not in canonical_relations:
                problems.append(f"[{name}] relation '{rel}' is not defined in {taxonomy_path.name}")
            elif desc != canonical_relations[rel]:
                problems.append(f"[{name}] relation '{rel}' wording differs from {taxonomy_path.name}")
            if rel not in used:
                problems.append(f"[{name}] relation '{rel}' is declared but no edge uses it")
        for edge in graph["edges"]:
            if edge.get("sign") not in VALID_SIGNS:
                problems.append(
                    f"[{name}] edge {edge['from']} -> {edge['to']} has sign {edge.get('sign')!r}; "
                    f"expected one of {sorted(VALID_SIGNS)}"
                )
        for node in graph["nodes"]:
            category = node.get("category", "")
            if category not in canonical_categories:
                problems.append(f"[{name}] node '{node['id']}' has non-canonical category '{category}'")
            if category != "external_plug":
                native_categories[node["id"]][name] = category

    for node_id, by_file in native_categories.items():
        if len(set(by_file.values())) > 1:
            problems.append(f"node '{node_id}' has conflicting categories across files: {by_file}")

    for name, graph in graphs.items():
        for node in graph["nodes"]:
            if node.get("category") != "external_plug":
                continue
            source = node.get("external_plug")
            if not source:
                problems.append(f"[{name}] external_plug '{node['id']}' does not cite its source *-domain.json file")
                continue
            if source == name:
                problems.append(f"[{name}] external_plug '{node['id']}' cites its own file as the source")
            elif source in graphs and source not in native_categories.get(node["id"], {}):
                problems.append(
                    f"[{name}] external_plug '{node['id']}' cites {source}, which does not define it natively"
                )

    return problems


def _duplicate_node_id_counts(graph: dict) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for n in graph["nodes"]:
        counts[n["id"]] += len(n.get("source_graphs", [1]))
    return counts


def trace_node(graph: dict, node_id: str) -> None:
    node = next((n for n in graph["nodes"] if n["id"] == node_id), None)
    if node is None:
        print(f"No node with id '{node_id}' found across the given files.", file=sys.stderr)
        sys.exit(1)

    print(f"=== {node_id} ===")
    print(f"label: {node['label']}")
    print(f"source_graphs: {', '.join(node['source_graphs'])}")
    if "variants" in node:
        print("variants:")
        for v in node["variants"]:
            print(f"  - [{v['source_graph']}] {v['definition']}")
    else:
        print(f"definition: {node['definition']}")

    incoming = [e for e in graph["edges"] if e["to"] == node_id]
    outgoing = [e for e in graph["edges"] if e["from"] == node_id]

    print(f"\n-- incoming ({len(incoming)}) --")
    for e in sorted(incoming, key=lambda e: e["source_graph"]):
        print(f"  [{e['source_graph']}] {e['from']} --{e['relation']}({e.get('sign','')})--> {node_id}")
        if e.get("mechanism"):
            print(f"      {e['mechanism']}")

    print(f"\n-- outgoing ({len(outgoing)}) --")
    for e in sorted(outgoing, key=lambda e: e["source_graph"]):
        print(f"  [{e['source_graph']}] {node_id} --{e['relation']}({e.get('sign','')})--> {e['to']}")
        if e.get("mechanism"):
            print(f"      {e['mechanism']}")


def find_path(graph: dict, from_id: str, to_id: str) -> None:
    adjacency: dict[str, list[dict]] = defaultdict(list)
    for e in graph["edges"]:
        adjacency[e["from"]].append(e)

    node_ids = {n["id"] for n in graph["nodes"]}
    if from_id not in node_ids or to_id not in node_ids:
        missing = [x for x in (from_id, to_id) if x not in node_ids]
        print(f"Unknown node id(s): {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    # BFS over directed edges for the shortest path
    queue = deque([(from_id, [])])
    visited = {from_id}
    while queue:
        current, path = queue.popleft()
        if current == to_id:
            print(f"Path found ({len(path)} edge(s)):")
            for e in path:
                print(f"  [{e['source_graph']}] {e['from']} --{e['relation']}({e.get('sign','')})--> {e['to']}")
                if e.get("mechanism"):
                    print(f"      {e['mechanism']}")
            return
        for e in adjacency[current]:
            nxt = e["to"]
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, path + [e]))

    print(f"No directed path found from '{from_id}' to '{to_id}' across the given files.")


def _find_mentions(obj, node_id: str, breadcrumb: str = "") -> list[tuple[str, str]]:
    """Recursively walk a watch_next dict/list and collect every string value
    that mentions node_id, tagged with its dotted key breadcrumb. A plain
    substring scan, not structured parsing -- watch_next shape differs per
    file, so the point is to surface the owner's existing prose/lists for a
    human or agent to read, not to extract a single typed value."""
    results: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            new_bc = f"{breadcrumb}.{k}" if breadcrumb else k
            if k == node_id:
                # e.g. watch_next.net_read.nodes.<node_id>: the value is keyed
                # by the node id itself, so surface it whole rather than
                # relying on a substring match inside it.
                text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                results.append((new_bc, text))
                continue
            results.extend(_find_mentions(v, node_id, new_bc))
    elif isinstance(obj, list):
        for v in obj:
            results.extend(_find_mentions(v, node_id, breadcrumb))
    elif isinstance(obj, str) and node_id in obj:
        results.append((breadcrumb, obj))
    return results


def load_watch_next(path: Path) -> dict:
    """The graph's latest watch_next from the SQLite store (not the JSON file).
    Raises WatchNextError on a missing DB, an unknown graph or a stale DB."""
    from stock_tracker.utils import watch_next_store
    return watch_next_store.read(path)


def resolve_plug_owner(filename: str) -> Path | None:
    for d in PLUG_SEARCH_DIRS:
        candidate = d / filename
        if candidate.exists():
            return candidate
    return None


def plug_status(paths: list[Path], dead_after_days: int | None = None, brief: bool = False) -> None:
    """For each given target file, find its external_plug nodes, resolve
    each one's owner file, and print the owner's watch_next date plus any
    text mentioning that node id. Read this before web-searching for a
    plugged node's current value -- the owner file that natively defines it
    has often already done that research, dated, for its own watch_next.

    With dead_after_days, an owner whose watch_next is older than that many
    days is printed as DEAD on one line and its mentions are skipped: no run
    refreshes it, so its reads are stale research, not a shortcut. brief keeps
    the first BRIEF_MENTIONS mentions per node, clipped to BRIEF_CHARS."""
    cap, chars = (BRIEF_MENTIONS, BRIEF_CHARS) if brief else (None, 500)
    for path in paths:
        graph = load_graph(path)
        target_wn = load_watch_next(path)
        target_date = target_wn.get("updated") or graph.get("meta", {}).get("as_of", "?")
        plug_nodes = [n for n in graph.get("nodes", []) if n.get("category") == "external_plug"]

        print(f"=== {path.name} (as_of/updated: {target_date}) ===")
        if not plug_nodes:
            print("  no external_plug nodes in this file.")
            continue

        by_owner: dict[str, list[str]] = defaultdict(list)
        for n in plug_nodes:
            by_owner[n.get("external_plug", "")].append(n["id"])

        for owner_name, node_ids in sorted(by_owner.items()):
            print(f"\n-- plugs into {owner_name or '(no external_plug source given)'} "
                  f"({', '.join(sorted(node_ids))}) --")
            if not owner_name:
                continue
            owner_path = resolve_plug_owner(owner_name)
            if owner_path is None:
                searched = ", ".join(str(d) for d in PLUG_SEARCH_DIRS)
                print(f"  [owner file not found -- searched {searched}]")
                continue

            owner_graph = load_graph(owner_path)
            owner_wn = load_watch_next(owner_path)
            owner_date = owner_wn.get("updated") or owner_graph.get("meta", {}).get("as_of", "?")
            stale_note = ""
            if owner_date != "?" and target_date != "?" and owner_date < target_date:
                stale_note = "  (older than the target file -- may not cover its latest run)"
            age = _age_days(owner_date)
            if dead_after_days is not None and age is not None and age > dead_after_days:
                print(f"  owner watch_next dated: {owner_date} -- DEAD ({age}d, over {dead_after_days}d): "
                      f"its reads are stale, not a source")
                for line in _dead_node_lines(sorted(node_ids), dead_after_days):
                    print(line)
                continue
            print(f"  owner watch_next dated: {owner_date}{stale_note}")

            if not owner_wn:
                print("  [owner file has no watch_next section -- read the owner file directly]")
                continue

            for node_id in sorted(node_ids):
                mentions = _find_mentions(owner_wn, node_id)
                if not mentions:
                    print(f"  [{node_id}] no direct mention in owner's watch_next -- read the owner file directly")
                    continue
                print(f"  [{node_id}] mentioned in owner's watch_next:")
                for key_path, text in mentions[:cap]:
                    snippet = text if len(text) <= chars else text[:chars] + " ...[truncated]"
                    print(f"    ({key_path}) {snippet}")
                if cap is not None and len(mentions) > cap:
                    print(f"    ... {len(mentions) - cap} more mentions (drop --brief to see them)")


BRIEF_MENTIONS = 3
BRIEF_CHARS = 240


METRICS_DB = Path.home() / "project-companion" / "data" / "graph_metrics.db"


def _store_newest(node_ids: list[str], db: Path = METRICS_DB) -> dict[str, tuple[str, str]]:
    """{node_id: (newest as_of, graph_file)} from graph_metrics.db, read-only.
    A plug owner's watch_next can be dead while a loader still writes the
    node's series (load-cot -> comex_futures_positioning)."""
    if not Path(db).exists() or not node_ids:
        return {}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute(
            f"SELECT node_id, MAX(as_of), graph_file FROM node_metrics WHERE node_id IN "
            f"({','.join('?' * len(node_ids))}) GROUP BY node_id", node_ids).fetchall()
    finally:
        con.close()
    return {n: (a, g) for n, a, g in rows}


def _dead_node_lines(node_ids: list[str], dead_after_days: int, db: Path = METRICS_DB) -> list[str]:
    """One line per plug node of a DEAD owner: the live store series when it
    has one newer than the cutoff, else that the run sources it itself."""
    newest = _store_newest(node_ids, db)
    out = []
    for n in node_ids:
        as_of, gf = newest.get(n, (None, None))
        age = _age_days(as_of) if as_of else None
        if age is not None and age <= dead_after_days:
            out.append(f"  [{n}] store live, newest {as_of} (under {gf}): mac graph_metrics get {n}")
        else:
            out.append(f"  [{n}] no live store series: source it yourself")
    return out


def _age_days(iso: str) -> int | None:
    try:
        return (date.today() - date.fromisoformat(iso[:10])).days
    except ValueError:
        return None


def link_density(paths: list[Path]) -> None:
    """Report cross-graph coupling from external_plug stubs: for each
    (importer -> owner) pair, how many plug nodes and how many edges touch
    those plugs, plus pairs coupled in both directions and plugs whose owner
    file is missing or does not natively define the node. Read-only; a high
    pair count or a two-way pair suggests a shared concept worth extracting
    into one owner graph."""
    pairs: dict[tuple[str, str], dict] = defaultdict(lambda: {"plugs": 0, "edges": 0})
    broken: list[str] = []
    totals: dict[str, list[int]] = {}
    for path in paths:
        graph = load_graph(path)
        plugs = {n["id"]: n.get("external_plug", "") for n in graph["nodes"]
                 if n.get("category") == "external_plug"}
        totals[path.name] = [len(graph["nodes"]), len(plugs)]
        for node_id, owner in plugs.items():
            edges = sum(1 for e in graph["edges"] if node_id in (e.get("from"), e.get("to")))
            owner_path = resolve_plug_owner(owner) if owner else None
            if owner_path is None:
                broken.append(f"{path.name}: {node_id} -> {owner or '(no owner)'} [owner file not found]")
                continue
            owner_ids = {n["id"] for n in load_graph(owner_path)["nodes"]
                         if n.get("category") != "external_plug"}
            if node_id not in owner_ids:
                broken.append(f"{path.name}: {node_id} -> {owner} [owner does not define it]")
            pair = pairs[(path.name, owner)]
            pair["plugs"] += 1
            pair["edges"] += edges

    print(f"{'importer':<48} {'owner':<48} plugs edges")
    for (src, dst), v in sorted(pairs.items(), key=lambda kv: (-kv[1]["plugs"], kv[0])):
        print(f"{src:<48} {dst:<48} {v['plugs']:>5} {v['edges']:>5}")

    two_way = sorted({tuple(sorted(k)) for k in pairs if (k[1], k[0]) in pairs})
    print("\nTwo-way coupled pairs:" if two_way else "\nNo two-way coupled pairs.")
    for a, b in two_way:
        print(f"  {a} <-> {b}  ({pairs[(a, b)]['plugs']} / {pairs[(b, a)]['plugs']} plugs)")

    print("\nPer-graph plug share (plugs / nodes), highest first:")
    for name, (n, pl) in sorted(totals.items(), key=lambda kv: -(kv[1][1] / max(kv[1][0], 1)))[:15]:
        print(f"  {name:<52} {pl:>3}/{n:<4} {pl / max(n, 1):.0%}")

    if broken:
        print(f"\n{len(broken)} broken plug(s):")
        for b in broken:
            print(f"  - {b}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path, help="graph JSON files to merge")
    parser.add_argument("-o", "--output", type=Path, help="write the combined graph to this file")
    parser.add_argument("--validate", action="store_true", help="only run validation, print problems and exit")
    parser.add_argument("--trace", metavar="NODE_ID", help="print every edge touching this node across all files")
    parser.add_argument("--path", nargs=2, metavar=("FROM_ID", "TO_ID"), help="find the shortest directed path between two nodes")
    parser.add_argument("--plug-status", action="store_true",
                        help="for each external_plug node in the given file(s), print the owner file's "
                             "watch_next date and any text mentioning that node id")
    parser.add_argument("--dead-after-days", type=int, metavar="N",
                        help="with --plug-status: one DEAD line, no mentions, for an owner whose "
                             "watch_next is older than N days")
    parser.add_argument("--brief", action="store_true",
                        help="with --plug-status: at most 3 mentions per node, 240 chars each")
    parser.add_argument("--links", action="store_true",
                        help="report cross-graph link density from external_plug stubs across the given files")
    parser.add_argument("--taxonomy", type=Path, default=DEFAULT_TAXONOMY,
                        help="canonical taxonomy every input graph is checked against (default: ontology/taxonomy.json)")
    args = parser.parse_args()

    for f in args.files:
        if not f.exists():
            print(f"File not found: {f}", file=sys.stderr)
            sys.exit(1)

    if args.links:
        link_density(args.files)
        return

    if args.plug_status:
        from stock_tracker.utils.watch_next_store import WatchNextError
        try:
            plug_status(args.files, args.dead_after_days, args.brief)
        except WatchNextError as e:
            sys.exit(f"error: {e}")
        return

    combined = merge_graphs(args.files)
    problems = validate(combined)
    if args.taxonomy.exists():
        problems += validate_taxonomy(args.files, args.taxonomy)

    if args.validate:
        if problems:
            print(f"{len(problems)} problem(s) found:")
            for p in problems:
                print(f"  - {p}")
            sys.exit(1)
        print(f"OK: {combined['meta']['total_nodes']} nodes, {combined['meta']['total_edges']} edges, no problems found.")
        return

    if problems:
        print(f"Warning: {len(problems)} problem(s) found in the merged graph:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)

    if args.trace:
        trace_node(combined, args.trace)
        return

    if args.path:
        find_path(combined, args.path[0], args.path[1])
        return

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(combined, f, indent=2, ensure_ascii=False)
        print(f"Wrote combined graph ({combined['meta']['total_nodes']} nodes, "
              f"{combined['meta']['total_edges']} edges) to {args.output}")
    else:
        print(f"{combined['meta']['total_nodes']} nodes, {combined['meta']['total_edges']} edges "
              f"across {len(args.files)} file(s). Pass -o to write, --trace NODE_ID or --path FROM TO to query.")


if __name__ == "__main__":
    main()
