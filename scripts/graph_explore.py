#!/usr/bin/env python3
"""
Explore the ontology / stock_knowledge_graphs JSON graphs as a real
directed graph, using networkx.

merge_graphs.py (same directory) already covers validate / --trace /
--path (shortest path) with the stdlib. This script is the analytical
counterpart: it loads one or more graph files into a networkx.DiGraph
and answers the "how does A reach B, and with what net sign" questions
that come up when reading a transmission chain across several graphs
(e.g. boj_policy_rate -> ... -> fii_equity_flows across
boj-policy-domain.json + fii-flows-domain.json + us-macro-domain.json,
which share external_plug node ids).

The graphs use signed edges ("sign": "+" | "-" | "±"). Each merged
(from, to) pair carries an interval in [-1, 1] (see CONFIDENCE_BANDS);
a path's interval is the product of its edges' intervals and its net
sign is read off it: "+" if wholly positive, "-" if wholly negative,
else "±". For single-source definite signs this equals the product of
signs; any "±" edge, or graphs disagreeing on an edge's sign, gives "±".

Usage (run from the repo root; default file set is every graph under
ontology/ and stock_knowledge_graphs/):

    # every signed simple path between two nodes, shortest first
    python3 scripts/graph_explore.py paths boj_policy_rate fii_equity_flows

    # restrict / widen the search
    python3 scripts/graph_explore.py paths usd_jpy india_vix --cutoff 6 --max 40

    # everything downstream of a node (use --reverse for upstream)
    python3 scripts/graph_explore.py blast carry_trade_positioning --depth 3

    # in/out edges of one node, with signs (sign-aware --trace)
    python3 scripts/graph_explore.py neighbors global_risk_sentiment

    # reflexive loops (optionally only those through a node)
    python3 scripts/graph_explore.py loops --through usd_jpy --max-len 8

    # which graphs to open for a node, graph name or label (reads the
    # cross-graph backbone, not the merged graph; --depth 2 follows causal
    # links one hop further, --why prints each edge's mechanism)
    python3 scripts/graph_explore.py backbone inr_strength
    python3 scripts/graph_explore.py backbone nvidia --depth 2

    # point at specific files instead of the default set (before or after
    # the sub-command)
    python3 scripts/graph_explore.py paths a b --files ontology/boj-policy-domain.json ontology/fii-flows-domain.json
    python3 scripts/graph_explore.py --files ontology/boj-policy-domain.json neighbors usd_jpy
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import networkx as nx

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GLOBS = ("ontology/*-domain.json", "stock_knowledge_graphs/*-domain.json")
BACKBONE_FILE = REPO_ROOT / "ontology" / "cross-graph-backbone-domain.json"


def default_files() -> list[Path]:
    # The backbone is a map of the other graphs, not part of them: its
    # derived edges would act as shortcuts and its overlap edges carry no
    # causal claim, so loading it into the merged graph corrupts paths,
    # blast radius and neighbours. Use the `backbone` sub-command for it.
    files: list[Path] = []
    for pattern in DEFAULT_GLOBS:
        files.extend(f for f in sorted(REPO_ROOT.glob(pattern)) if f.name != BACKBONE_FILE.name)
    return files


# Edge strength as an interval inside [-1, 1]. Confidence says how sure a
# graph is that the link exists, not how strong it is, so these magnitudes
# are a ranking convention only: computed at load, never written to a graph.
# "+" -> [a, b], "-" -> [-b, -a], "±" -> [-b, +b]; a missing or unknown
# confidence is treated as low.
CONFIDENCE_BANDS = {"high": (0.7, 1.0), "medium": (0.4, 0.7), "low": (0.1, 0.4)}


def edge_interval(sign: str, confidence: str) -> tuple[float, float]:
    a, b = CONFIDENCE_BANDS.get(confidence or "low", CONFIDENCE_BANDS["low"])
    if sign == "+":
        return (a, b)
    if sign == "-":
        return (-b, -a)
    return (-b, b)


def interval_sign(iv: tuple[float, float]) -> str:
    lo, hi = iv
    return "+" if lo > 0 else "-" if hi < 0 else "±"


def interval_mul(x: tuple[float, float], y: tuple[float, float]) -> tuple[float, float]:
    corners = (x[0] * y[0], x[0] * y[1], x[1] * y[0], x[1] * y[1])
    return (min(corners), max(corners))


def owner_rank(path: Path) -> int:
    """Precedence among native definitions of a shared id: ontology/ first,
    then accounting-fundamentals, then a sector-signal graph, then a company graph."""
    if path.parent.name == "ontology":
        return 0
    if path.name == "accounting-fundamentals-domain.json":
        return 1
    if path.name.endswith("-sector-signal-domain.json"):
        return 2
    return 3


def _owner_definition(defs: list[tuple[Path, dict]]) -> dict:
    """Pick the definition of one node id from every file that carries it.

    A native definition (category other than external_plug) beats a stub.
    Among natives, the file a stub names in its external_plug field wins;
    otherwise owner_rank, then file name -- never load order.
    """
    natives = [(p, n) for p, n in defs if n.get("category") != "external_plug"]
    if not natives:
        return min(defs, key=lambda d: d[0].name)[1]
    named = {n.get("external_plug") for _, n in defs if n.get("category") == "external_plug"}
    for p, n in natives:
        if p.name in named:
            return n
    return min(natives, key=lambda d: (owner_rank(d[0]), d[0].name))[1]


def load_into_graph(paths: list[Path]) -> nx.DiGraph:
    """Build one DiGraph from the given graph files, independent of load order.

    Nodes are deduped by id; label/category/definition come from the owner
    graph (see _owner_definition) and every source file is recorded on
    `source_graphs`. A node no file defines stays dangling=True.

    Each (u, v) pair keeps every distinct (relation, sign, source) under
    `edges`, plus `interval` -- the smallest interval covering every
    source's edge_interval -- and `sign` derived from it, so sources that
    disagree on sign give "±". `conflict` lists the disagreeing
    (source, sign) entries, empty when they agree. `relation` joins the
    distinct relations with "|".
    """
    g = nx.DiGraph()
    defs: dict[str, list[tuple[Path, dict]]] = {}
    pairs: dict[tuple[str, str], list[dict]] = {}
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"skip {path.name}: {exc}", file=sys.stderr)
            continue
        if not isinstance(data, dict) or "nodes" not in data or "edges" not in data:
            # not a graph-schema file (README, tool config, ...)
            continue
        src = path.name
        for node in data.get("nodes", []):
            defs.setdefault(node["id"], []).append((path, node))
        for edge in data.get("edges", []):
            u, v = edge.get("from"), edge.get("to")
            if u is None or v is None:
                continue
            entry = {
                "relation": edge.get("relation", ""),
                "sign": edge.get("sign", "±") or "±",
                "confidence": edge.get("confidence", ""),
                "mechanism": edge.get("mechanism", ""),
                "source": src,
            }
            bucket = pairs.setdefault((u, v), [])
            key = (entry["relation"], entry["sign"], src)
            if all((e["relation"], e["sign"], e["source"]) != key for e in bucket):
                bucket.append(entry)

    for nid, nd in defs.items():
        owner = _owner_definition(nd)
        g.add_node(
            nid,
            label=owner.get("label", ""),
            category=owner.get("category", ""),
            definition=owner.get("definition", ""),
            source_graphs=[p.name for p, _ in nd],
        )
    for (u, v), entries in pairs.items():
        for endpoint in (u, v):
            if endpoint not in g:
                g.add_node(endpoint, label="", category="", definition="",
                           source_graphs=[entries[0]["source"]], dangling=True)
        ivs = [edge_interval(e["sign"], e["confidence"]) for e in entries]
        iv = (min(x[0] for x in ivs), max(x[1] for x in ivs))
        signs = {e["sign"] for e in entries}
        g.add_edge(
            u, v,
            edges=entries,
            interval=iv,
            sign=interval_sign(iv),
            relation="|".join(dict.fromkeys(e["relation"] for e in entries)),
            conflict=sorted({(e["source"], e["sign"]) for e in entries}) if len(signs) > 1 else [],
        )
    return g


def path_interval(g: nx.DiGraph, path: list[str]) -> tuple[float, float]:
    iv = (1.0, 1.0)
    for u, v in zip(path, path[1:]):
        iv = interval_mul(iv, g[u][v]["interval"])
    return iv


def path_sign(g: nx.DiGraph, path: list[str]) -> str:
    """Net sign of `path` from its interval product: '+', '-' or '±' (ambiguous)."""
    return interval_sign(path_interval(g, path))


def path_conflicts(g: nx.DiGraph, path: list[str]) -> list[str]:
    out = []
    for u, v in zip(path, path[1:]):
        c = g[u][v]["conflict"]
        if c:
            out.append(f"{u} -> {v}: " + ", ".join(f"{s} {sg}" for s, sg in c))
    return out


def _fmt_iv(iv: tuple[float, float]) -> str:
    return f"[{iv[0]:+.2f}, {iv[1]:+.2f}]"


def label(g: nx.DiGraph, nid: str) -> str:
    lab = g.nodes.get(nid, {}).get("label", "")
    return f"{nid} ({lab})" if lab else nid


def require_node(g: nx.DiGraph, nid: str) -> None:
    if nid not in g:
        sys.exit(f"unknown node id: {nid!r} (not in the loaded graphs)")


def cmd_paths(g: nx.DiGraph, args: argparse.Namespace) -> None:
    require_node(g, args.source)
    require_node(g, args.target)
    paths = nx.all_simple_paths(g, args.source, args.target, cutoff=args.cutoff)
    paths = sorted(paths, key=len)[: args.max]
    if not paths:
        print(f"no directed path {args.source} -> {args.target} within cutoff {args.cutoff}")
        return
    print(f"{len(paths)} path(s) {label(g, args.source)} -> {label(g, args.target)} "
          f"(cutoff {args.cutoff}), shortest first:\n")
    for i, path in enumerate(paths, 1):
        iv = path_interval(g, path)
        print(f"[{i}] net sign {interval_sign(iv)} {_fmt_iv(iv)}   ({len(path) - 1} hops)")
        for c in path_conflicts(g, path):
            print(f"      conflicting signs: {c}")
        for u, v in zip(path, path[1:]):
            print(f"      {label(g, u)}")
            for e in g[u][v]["edges"]:
                print(f"        --{e['relation']}/{e['sign']}--> "
                      f"[{e['confidence']}] [{e['source']}] {e['mechanism']}")
        print(f"      {label(g, path[-1])}\n")


def cmd_blast(g: nx.DiGraph, args: argparse.Namespace) -> None:
    require_node(g, args.node)
    view = g.reverse(copy=False) if args.reverse else g
    if args.depth:
        reach = set(nx.ego_graph(view, args.node, radius=args.depth).nodes) - {args.node}
    else:
        reach = nx.descendants(view, args.node)
    direction = "upstream of" if args.reverse else "downstream of"
    print(f"{len(reach)} node(s) {direction} {label(g, args.node)}"
          + (f" within {args.depth} hop(s)" if args.depth else "") + ":\n")
    for nid in sorted(reach):
        print(f"  {label(g, nid)}  [{', '.join(g.nodes[nid]['source_graphs'])}]")


def cmd_neighbors(g: nx.DiGraph, args: argparse.Namespace) -> None:
    require_node(g, args.node)
    print(f"{label(g, args.node)}  [{', '.join(g.nodes[args.node]['source_graphs'])}]\n")
    print("  inbound:")
    for u in sorted(g.predecessors(args.node)):
        for e in g[u][args.node]["edges"]:
            print(f"    {label(g, u)}  --{e['relation']}/{e['sign']}-->  [{e['source']}]")
    print("\n  outbound:")
    for v in sorted(g.successors(args.node)):
        for e in g[args.node][v]["edges"]:
            print(f"    --{e['relation']}/{e['sign']}-->  {label(g, v)}  [{e['source']}]")


def cmd_loops(g: nx.DiGraph, args: argparse.Namespace) -> None:
    if args.through:
        require_node(g, args.through)
    # length_bound keeps simple_cycles tractable on the full merged graph
    # (unbounded enumeration is exponential and does not terminate here).
    search = g
    if args.through:
        # only cycles through the node can live in the sub-graph of nodes
        # both reachable from it and able to reach it
        keep = ({args.through}
                | nx.descendants(g, args.through) & nx.ancestors(g, args.through))
        search = g.subgraph(keep)
    cycles = [c for c in nx.simple_cycles(search, length_bound=args.max_len)
              if not args.through or args.through in c]
    cycles.sort(key=len)
    print(f"{len(cycles)} cycle(s)"
          + (f" through {args.through}" if args.through else "")
          + (f" of length <= {args.max_len}" if args.max_len else "") + ":\n")
    for i, cyc in enumerate(cycles, 1):
        ring = cyc + [cyc[0]]
        iv = path_interval(g, ring)
        print(f"[{i}] net sign {interval_sign(iv)} {_fmt_iv(iv)}   len {len(cyc)}")
        print(f"      {' -> '.join(ring)}")
        for c in path_conflicts(g, ring):
            print(f"      conflicting signs: {c}")
        print()


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _short(graph_file: str) -> str:
    return graph_file.removesuffix("-domain.json")


def load_backbone(path: Path = BACKBONE_FILE) -> dict:
    if not path.exists():
        sys.exit(f"{path.name} not found; build it with scripts/build_backbone.py")
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_backbone(bb: dict, query: str) -> tuple[list[str], str]:
    """Backbone node ids matching `query`, and how they matched.

    Order: exact node id, then a graph-name fragment (all of that graph's
    nodes), then a fragment of a node id or label.
    """
    nodes = {n["id"]: n for n in bb["nodes"]}
    if query in nodes:
        return [query], "node"
    nq = _norm(query)
    if not nq:
        return [], "none"
    graphs = sorted({_short(n["external_plug"]) for n in nodes.values() if nq in _norm(_short(n["external_plug"]))})
    if graphs:
        ids = [i for i, n in nodes.items() if _short(n["external_plug"]) in graphs]
        return ids, "graph " + ", ".join(graphs)
    ids = [i for i, n in nodes.items() if nq in _norm(i) or nq in _norm(n["label"])]
    return ids, "text" if ids else "none"


def source_owners(node_id: str) -> list[str]:
    """Graphs that natively define `node_id` (it may not be a backbone node)."""
    owners = []
    for path in default_files():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"skip {path.name}: {exc}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            continue
        if any(n["id"] == node_id and n.get("category") != "external_plug" for n in data.get("nodes", [])):
            owners.append(_short(path.name))
    return owners


def cmd_backbone(_g, args: argparse.Namespace) -> None:
    bb = load_backbone()
    nodes = {n["id"]: n for n in bb["nodes"]}
    by_graph: dict[str, list[str]] = {}
    for nid, n in nodes.items():
        by_graph.setdefault(_short(n["external_plug"]), []).append(nid)

    def tag(nid: str) -> str:
        return f"{nid} ({nodes[nid]['label']}) [{_short(nodes[nid]['external_plug'])}]"

    ids, how = resolve_backbone(bb, args.query)
    if not ids:
        owners = source_owners(args.query)
        if not owners:
            sys.exit(f"no backbone node, graph or label matches {args.query!r}")
        print(f"{args.query} is not a backbone node; it is defined in: {', '.join(owners)}")
        for g in owners:
            print(f"\nentry points in the backbone for {g}:")
            for nid in by_graph.get(g, []):
                print(f"  {tag(nid)}")
        return

    out_e: dict[str, list[dict]] = {}
    in_e: dict[str, list[dict]] = {}
    for e in bb["edges"]:
        out_e.setdefault(e["from"], []).append(e)
        in_e.setdefault(e["to"], []).append(e)

    def conf_rank(e: dict) -> tuple:
        return ({"high": 0, "medium": 1, "low": 2}.get(e.get("confidence"), 3), e.get("origin", ""))

    def count(e: dict) -> str:
        m = re.search(r"define (\d+) of the same terms", e.get("mechanism", ""))
        return m.group(1) if m else "?"

    def show_edges(nid: str, indent: str, causal_only: bool) -> None:
        for e in sorted(out_e.get(nid, []), key=conf_rank):
            if e["origin"] == "overlap":
                if not causal_only:
                    print(f"{indent}~ overlaps with {tag(e['to'])}: {count(e)} shared terms (no causal claim)")
                continue
            print(f"{indent}--{e['relation']}/{e['sign']} [{e['confidence']}, {e['origin']}]--> {tag(e['to'])}")
            if args.why:
                print(f"{indent}    {e.get('mechanism', '')}")
        for e in sorted(in_e.get(nid, []), key=conf_rank):
            if e["origin"] == "overlap":
                if not causal_only:
                    print(f"{indent}~ overlaps with {tag(e['from'])}: {count(e)} shared terms (no causal claim)")
                continue
            print(f"{indent}{tag(e['from'])} --{e['relation']}/{e['sign']} [{e['confidence']}, {e['origin']}]--> (this)")
            if args.why:
                print(f"{indent}    {e.get('mechanism', '')}")

    print(f"match: {how} ({len(ids)} backbone node(s))\n")
    causal_graphs: dict[str, int] = {}
    overlap_graphs: set[str] = set()
    for nid in ids:
        print(tag(nid))
        if not out_e.get(nid) and not in_e.get(nid):
            print("  (no backbone links; open its graph directly)")
        show_edges(nid, "  ", causal_only=False)
        print()
        own = _short(nodes[nid]["external_plug"])
        for e in out_e.get(nid, []) + in_e.get(nid, []):
            other = e["to"] if e["from"] == nid else e["from"]
            g = _short(nodes[other]["external_plug"])
            if g == own:
                continue
            if e["origin"] == "overlap":
                overlap_graphs.add(g)
            else:
                causal_graphs[g] = min(causal_graphs.get(g, 1), 1)

    # deeper causal neighbourhood (derived/curated edges only, either direction)
    def causal_neighbours(nid: str) -> set[str]:
        return {(e["to"] if e["from"] == nid else e["from"])
                for e in out_e.get(nid, []) + in_e.get(nid, []) if e["origin"] != "overlap"}

    seen = set(ids)
    frontier = set().union(*(causal_neighbours(i) for i in ids)) - seen  # hop 1, already listed above
    seen |= frontier
    for hop in range(2, args.depth + 1):
        nxt = set().union(*(causal_neighbours(n) for n in frontier)) - seen if frontier else set()
        if not nxt:
            break
        print(f"hop {hop} (causal links only):")
        for nid in sorted(nxt):
            print(f"  {tag(nid)}")
            g = _short(nodes[nid]["external_plug"])
            causal_graphs.setdefault(g, hop)
        seen |= nxt
        frontier = nxt
        print()

    start = sorted({_short(nodes[i]["external_plug"]) for i in ids})
    print("graphs to open:")
    print("  start: " + ", ".join(start))
    for g, hop in sorted(causal_graphs.items(), key=lambda kv: (kv[1], kv[0])):
        if g not in start:
            print(f"  causal link, hop {hop}: {g}")
    for g in sorted(overlap_graphs - set(causal_graphs) - set(start)):
        print(f"  overlap only (shared vocabulary): {g}")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--files", nargs="+", type=Path, default=None,
                        help="graph JSON files to load (default: every graph under "
                             "ontology/ and stock_knowledge_graphs/); accepted "
                             "before or after the sub-command")

    p = argparse.ArgumentParser(description=__doc__, parents=[common],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("paths", parents=[common], help="signed simple paths between two nodes")
    sp.add_argument("source")
    sp.add_argument("target")
    sp.add_argument("--cutoff", type=int, default=5, help="max hops (default 5)")
    sp.add_argument("--max", type=int, default=25, help="max paths to print (default 25)")
    sp.set_defaults(func=cmd_paths)

    sb = sub.add_parser("blast", parents=[common], help="all nodes reachable from (or to) a node")
    sb.add_argument("node")
    sb.add_argument("--reverse", action="store_true", help="upstream instead of downstream")
    sb.add_argument("--depth", type=int, default=0, help="limit to N hops (default: unlimited)")
    sb.set_defaults(func=cmd_blast)

    sn = sub.add_parser("neighbors", parents=[common], help="in/out edges of one node, with signs")
    sn.add_argument("node")
    sn.set_defaults(func=cmd_neighbors)

    sl = sub.add_parser("loops", parents=[common], help="reflexive loops (simple cycles)")
    sl.add_argument("--through", default=None, help="only cycles containing this node")
    sl.add_argument("--max-len", type=int, default=8, help="max cycle length (default 8)")
    sl.set_defaults(func=cmd_loops)

    sk = sub.add_parser("backbone", parents=[common],
                        help="which graphs to open for a node id, graph name or label (reads the cross-graph backbone)")
    sk.add_argument("query", help="backbone node id, graph-name fragment (e.g. nvidia) or label fragment")
    sk.add_argument("--depth", type=int, default=1, help="follow causal links this many hops (default 1)")
    sk.add_argument("--why", action="store_true", help="print each edge's mechanism")
    sk.set_defaults(func=cmd_backbone)
    return p


SUBCOMMANDS = ("paths", "blast", "neighbors", "loops", "backbone")


def hoist_leading_files(argv: list[str]) -> list[str]:
    # --files is nargs="+", so placed before the sub-command it swallows the
    # sub-command name and its positionals as paths ("required: cmd"). Move
    # that leading block after the sub-command's arguments, where it parses.
    idx = next((i for i, a in enumerate(argv) if a in SUBCOMMANDS), None)
    if idx is None or "--files" not in argv[:idx]:
        return argv
    return argv[idx:] + argv[:idx]


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    args = build_parser().parse_args(hoist_leading_files(argv))
    if args.cmd == "backbone":
        args.func(None, args)
        return
    files = args.files if args.files is not None else default_files()
    files = [f if f.is_absolute() else (REPO_ROOT / f) for f in files]
    g = load_into_graph(files)
    if g.number_of_nodes() == 0:
        sys.exit("no graph nodes loaded")
    print(f"loaded {g.number_of_nodes()} nodes / {g.number_of_edges()} edges "
          f"from {len(files)} file(s)\n", file=sys.stderr)
    args.func(g, args)


if __name__ == "__main__":
    main()
