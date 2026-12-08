#!/usr/bin/env python3
"""
Rebuild ontology/cross-graph-backbone-domain.json: one graph that gives a
quick idea of every other graph under ontology/ and stock_knowledge_graphs/.

Three nodes are picked from each graph and linked across graphs. Every
node in the backbone is an `external_plug` naming the graph that owns it.
Any two graphs are linked by at most PAIR_CAP edges (sparse by design).

Node pick per graph (each id used by only one graph):
  1. the terminal `outcome` node,
  2. the native node that reaches the most other graphs within 3 hops,
  3. the most-connected remaining native node.
Ids defined natively in two or more stock_knowledge_graphs files are never
picked and never passed through: merging fuses them across unrelated
companies (valuation_multiple, earnings_power, ...), which would draw
false links.

Edge origins:
  derived  a 1-3 hop path that already exists in the source graphs
           (relation transmits_to, mechanism names the path), at most
           OUT_CAP outgoing cross-graph links per node.
  curated  hand-written links from scripts/backbone_curated_edges.json,
           used only when both endpoints are in the current pick; the
           unused ones are reported, never deleted.
  overlap  each graph links to its two most-overlapping peers by shared
           node-id count (relation shares_drivers_with, low confidence, no
           causal claim); only added for pairs with no other edge. Without
           these, 21 graphs have no derived path to any other graph.

Usage (from the repo root):

    python3 scripts/build_backbone.py            # rewrite the backbone file
    python3 scripts/build_backbone.py --check    # exit 1 if the file is stale
    python3 scripts/build_backbone.py --stats    # print coverage, write nothing

After a rebuild, validate with
    python3 scripts/merge_graphs.py --validate ontology/*.json stock_knowledge_graphs/*.json
and update the backbone entry in ontology/README.md if the counts changed.
"""
import argparse
import collections
import glob
import json
import sys
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ontology" / "cross-graph-backbone-domain.json"
CURATED = ROOT / "scripts" / "backbone_curated_edges.json"
TAXONOMY = ROOT / "ontology" / "taxonomy.json"

HOPS = 3
OUT_CAP = 3
PAIR_CAP = 3
PEERS = 2
CONF_RANK = {"high": 3, "medium": 2, "low": 1}
CONF_NAME = {3: "high", 2: "medium", 1: "low"}
SORT_CONF = {"high": 0, "medium": 1, "low": 2}


def load_graphs():
    files = sorted(glob.glob(str(ROOT / "ontology/*-domain.json"))) + sorted(
        glob.glob(str(ROOT / "stock_knowledge_graphs/*-domain.json")))
    per = {}
    for f in files:
        if "cross-graph-backbone" in f:
            continue
        per[Path(f).name] = json.load(open(f))
    company = {Path(f).name for f in glob.glob(str(ROOT / "stock_knowledge_graphs/*-domain.json"))}
    return per, company


def sgn(signs):
    return next(iter(signs)) if len(signs) == 1 else "±"


def mul(a, b):
    if "±" in (a, b):
        return "±"
    return "+" if a == b else "-"


class Backbone:
    def __init__(self):
        self.per, company = load_graphs()
        self.owner = {}
        self.cat = {}
        self.label = {}
        self.proxy = {}
        for nm, g in self.per.items():
            for n in g["nodes"]:
                if n["category"] != "external_plug":
                    self.owner.setdefault(n["id"], nm)
        for nm, g in self.per.items():
            for n in g["nodes"]:
                if self.owner.get(n["id"]) == nm:
                    self.cat[n["id"]] = n["category"]
                    self.label[n["id"]] = n["label"]
                    self.proxy[n["id"]] = n.get("proxy")
        ndef = collections.Counter()
        for nm in company:
            for n in self.per[nm]["nodes"]:
                if n["category"] != "external_plug":
                    ndef[n["id"]] += 1
        self.generic = {i for i, c in ndef.items() if c >= 2}

        # merged edge view: signs unioned, confidence = weakest
        self.adj = collections.defaultdict(dict)
        self.digraph = nx.DiGraph()
        for g in self.per.values():
            for e in g["edges"]:
                d = self.adj[e["from"]].setdefault(e["to"], {"signs": set(), "conf": 3})
                d["signs"].add(e["sign"])
                d["conf"] = min(d["conf"], CONF_RANK.get(e.get("confidence"), 2))
                self.digraph.add_edge(e["from"], e["to"])
        safe = [n for n in self.digraph if n not in self.generic]
        self.safe = self.digraph.subgraph(safe).copy()
        self.native = {nm: [n["id"] for n in g["nodes"]
                            if self.owner.get(n["id"]) == nm and n["id"] not in self.generic]
                       for nm, g in self.per.items()}
        self.own_deg = {}
        for nm, g in self.per.items():
            d = collections.Counter()
            for e in g["edges"]:
                d[e["from"]] += 1
                d[e["to"]] += 1
            self.own_deg[nm] = d
        self._bridge = {}

    # ---- selection ----
    def bridge(self, n):
        if n not in self._bridge:
            out = set()
            for H in (self.safe, self.safe.reverse(copy=False)):
                if n in H:
                    for k in nx.single_source_shortest_path_length(H, n, cutoff=HOPS):
                        if k != n and self.owner.get(k):
                            out.add(self.owner[k])
            self._bridge[n] = len(out)
        return self._bridge[n]

    def select(self):
        picks = {}
        for nm in self.per:
            d = self.own_deg[nm]
            outs = sorted((n for n in self.native[nm] if self.cat[n] == "outcome"), key=lambda n: -d[n])
            o = outs[0] if outs else None
            rest = [n for n in self.native[nm] if n != o]
            b = max(rest, key=lambda n: (self.bridge(n), d[n])) if rest else None
            rest2 = sorted((n for n in rest if n != b), key=lambda n: -d[n])
            picks[nm] = [x for x in [o, b] + rest2 if x][:3]
        seen, out = set(), {}
        for nm, lst in picks.items():
            out[nm] = []
            for n in lst:
                if n not in seen:
                    out[nm].append(n)
                    seen.add(n)
        return out

    # ---- derived links ----
    def derive(self, S):
        links = {}
        for s in S:
            frontier = [(s, [s], "+", 3)]
            seen = {s: 0}
            for h in range(HOPS):
                nxt = []
                for u, path, sign, conf in frontier:
                    for v, d in self.adj[u].items():
                        if v in path or (v in self.generic and v not in S):
                            continue
                        sg = mul(sign, sgn(d["signs"]))
                        cf = min(conf, d["conf"])
                        if v in S:
                            if v != s and (s, v) not in links:
                                links[(s, v)] = (path + [v], sg, cf)
                            continue
                        if v in seen and seen[v] <= h:
                            continue
                        seen[v] = h
                        nxt.append((v, path + [v], sg, cf))
                frontier = nxt
        by = collections.defaultdict(list)
        for (a, b), (p, sg, cf) in links.items():
            by[a].append((len(p) - 1, 0 if sg != "±" else 1, -cf, b, p, sg, cf, S[a] != S[b]))
        keep = {}
        for a, lst in by.items():
            for x in sorted(y for y in lst if y[7])[:OUT_CAP]:
                keep[(a, x[3])] = (x[4], x[5], x[6])
            for x in lst:
                if not x[7] and x[0] == 1:
                    keep[(a, x[3])] = (x[4], x[5], x[6])
        return [{"from": a, "to": b, "relation": "transmits_to", "sign": sg,
                 "confidence": CONF_NAME[cf], "origin": "derived", "hops": len(p) - 1,
                 "mechanism": "Existing-graph path: " + " -> ".join(p)}
                for (a, b), (p, sg, cf) in keep.items()]

    # ---- build ----
    def build(self):
        tax = json.load(open(TAXONOMY))
        sel = self.select()
        S = {n: g for g, lst in sel.items() for n in lst}
        edges = self.derive(S)

        curated = json.load(open(CURATED))["edges"]
        unused = []
        idx = {(e["from"], e["to"]): e for e in edges}
        for c in curated:
            if c["from"] not in S or c["to"] not in S:
                unused.append(c)
                continue
            if c["relation"] not in tax["relation_types"]:
                raise SystemExit(f"curated edge uses unknown relation {c['relation']!r}")
            new = {**c, "origin": "curated"}
            if (c["from"], c["to"]) in idx:
                old = idx[(c["from"], c["to"])]
                old.clear()
                old.update(new)
            else:
                edges.append(new)
                idx[(c["from"], c["to"])] = new

        edges += self.overlap_edges(sel, S, edges)
        edges = self.pair_cap(edges, S)

        nodes = []
        for gname, lst in sel.items():
            for n in lst:
                d = {"id": n, "label": self.label[n], "category": "external_plug"}
                if self.proxy[n]:
                    d["proxy"] = self.proxy[n]
                d["definition"] = f"External plug ({gname}). {self.label[n]}."
                d["external_plug"] = gname
                nodes.append(d)

        used = sorted({e["relation"] for e in edges})
        graph = {
            "meta": {
                "title": "Cross-graph backbone ontology graph",
                "as_of": max(g["meta"].get("as_of", "") for g in self.per.values()),
                "frame": (f"Standalone map that picks three nodes from each ontology/ and stock_knowledge_graphs/ graph "
                          f"({len(sel)} graphs, {len(nodes)} nodes) and links them across graphs, so one graph gives a quick "
                          "idea of all the graphs. Node pick per graph: the terminal outcome, the native node that reaches the "
                          "most other graphs, and the most-connected native node, skipping ids that several company graphs "
                          "define separately. Every node is an external_plug pointing at the graph that owns it. Edges carry "
                          "an origin: derived (a 1-3 hop path that already exists in the source graphs), curated (hand-authored, "
                          "with confidence) or overlap (a graph links to its two most-overlapping peers by shared-term count, "
                          "relation shares_drivers_with, low confidence). Sparsity rule: any two graphs are linked by at most "
                          f"{PAIR_CAP} edges. Rebuild with scripts/build_backbone.py. Reference material only, tracked in git; "
                          "an update needs its own commit."),
                "how_to_read": {
                    "convention": ("An edge says how an increase in the source moves the target, except origin=overlap edges, "
                                   "which are undirected overlap links between two graphs' representative nodes and make no causal "
                                   "claim. Read origin=derived edges as compressed paths (the mechanism names the path); read "
                                   "origin=curated edges as judgement calls with their confidence."),
                    "caveat": ("Node picks trade prominence for connectedness, so some are structural bridges rather than headline "
                               "nodes. Company graphs mostly connect through overlap links, because their shared ids are blocked "
                               "from derived paths (merging fuses those ids across unrelated companies).")
                }
            },
            "relation_types": {k: tax["relation_types"][k] for k in used},
            "nodes": nodes,
            "edges": edges,
        }
        return graph, S, unused

    def overlap_edges(self, sel, S, edges):
        ids = {nm: {n["id"] for n in g["nodes"]} for nm, g in self.per.items()}

        def rep(g):
            outs = [n for n in sel[g] if self.cat[n] == "outcome"]
            return outs[0] if outs else sel[g][0]

        linked = {tuple(sorted((S[e["from"]], S[e["to"]]))) for e in edges}
        pairs = {}
        for g in sel:
            peers = sorted(((len(ids[g] & ids[o]), o) for o in sel if o != g and ids[g] & ids[o]),
                           key=lambda x: (-x[0], x[1]))[:PEERS]
            for v, o in peers:
                pairs[tuple(sorted((g, o)))] = v
        out = []
        for (a, b), v in sorted(pairs.items(), key=lambda x: (-x[1], x[0])):
            if (a, b) in linked:
                continue
            out.append({"from": rep(a), "to": rep(b), "relation": "shares_drivers_with", "sign": "±",
                        "confidence": "low", "origin": "overlap",
                        "mechanism": (f"{a[:-12]} and {b[:-12]} define {v} of the same terms (shared-id count), "
                                      "so they are exposed to a common set of drivers.")})
        return out

    @staticmethod
    def pair_cap(edges, S):
        grp = collections.defaultdict(list)
        for e in edges:
            grp[tuple(sorted((S[e["from"]], S[e["to"]])))].append(e)
        kept = []
        for k, lst in grp.items():
            if k[0] == k[1]:
                kept += lst
                continue
            lst.sort(key=lambda e: (0 if e["origin"] == "curated" else 1 if e["origin"] == "derived" else 2,
                                    e.get("hops", 0), SORT_CONF[e["confidence"]]))
            kept += lst[:PAIR_CAP]
        return kept


def stats(graph, S, unused):
    own = {n["id"]: n["external_plug"] for n in graph["nodes"]}
    gl = nx.Graph()
    gl.add_nodes_from(set(own.values()))
    per_pair = collections.Counter()
    for e in graph["edges"]:
        a, b = own[e["from"]], own[e["to"]]
        if a != b:
            gl.add_edge(a, b)
            per_pair[tuple(sorted((a, b)))] += 1
    linked = {x for e in graph["edges"] for x in (e["from"], e["to"])}
    return {
        "graphs": gl.number_of_nodes(),
        "nodes": len(graph["nodes"]),
        "edges": len(graph["edges"]),
        "origins": dict(collections.Counter(e["origin"] for e in graph["edges"])),
        "graph_components": nx.number_connected_components(gl),
        "isolated_graphs": [n for n in gl if gl.degree(n) == 0],
        "max_links_per_graph_pair": max(per_pair.values()) if per_pair else 0,
        "unlinked_nodes": len(graph["nodes"]) - len(linked),
        "curated_unused": [f"{c['from']} -> {c['to']}" for c in unused],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="exit 1 if the backbone file differs from a fresh build")
    ap.add_argument("--stats", action="store_true", help="print coverage, write nothing")
    args = ap.parse_args()

    graph, S, unused = Backbone().build()
    text = json.dumps(graph, indent=2, ensure_ascii=False) + "\n"
    st = stats(graph, S, unused)
    print(json.dumps(st, indent=2, ensure_ascii=False))
    if args.stats:
        return 0
    if args.check:
        if not OUT.exists() or OUT.read_text() != text:
            print("STALE: run scripts/build_backbone.py", file=sys.stderr)
            return 1
        print("up to date")
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
