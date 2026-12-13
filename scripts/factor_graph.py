#!/usr/bin/env python3
"""
Turn a signed ontology graph (ontology/ or stock_knowledge_graphs/) into a
factor graph and run loopy sum-product belief propagation on it.

Model
-----
* One binary variable per node: 1 = the node is HIGH / elevated (in the
  direction its own definition names), 0 = LOW. With no evidence every
  node is 0.5.
* One factor per node that has incoming edges, over (child, *parents):
      P(child=1 | parents) = sigmoid( sum_i w_i * sign_i * s_i / sqrt(k) )
  where s_i = +1 if parent i is HIGH else -1, sign_i is the edge's "+"/"-",
  k is the number of usable parents and w_i comes from the edge's
  confidence (high 2.0, medium 1.2, low 0.6). "±" edges have no
  determinate direction, so they get w=0 (kept in the export, inert in
  inference). The sqrt(k) keeps a many-parent node from saturating.
* Root nodes (no incoming edges) get a flat unary prior. Evidence clamps a
  variable to 0 or 1.

The graph has cycles (the reflexive loops in meta.how_to_read), so the
product of per-node conditionals is an *unnormalised* measure, not a proper
Bayesian network; BP is approximate on it. `check` compares BP with Gibbs
sampling on the same factors so you can see how far to trust it.

Usage (from the repo root):
    python3 scripts/factor_graph.py build [-o out.json]
    python3 scripts/factor_graph.py infer --evidence esop_cost=0 gmv=1 [--target NODE]
    python3 scripts/factor_graph.py infer --evidence-file stock_knowledge_graphs/paytm-net-read-evidence.json
    python3 scripts/factor_graph.py check [--evidence ...]
    python3 scripts/factor_graph.py snapshot --evidence-file F [--slug S] [--as-of YYYY-MM-DD]
    python3 scripts/factor_graph.py backfill      # fill ret_1d/5d/20d for stored snapshots
    python3 scripts/factor_graph.py history [--slug S]
Snapshots land in ~/project-companion/data/factor_snapshots.db (stock_tracker/utils/factor_snapshots.py).
Default graph: stock_knowledge_graphs/paytm-fintech-growth-prospects-domain.json
(override with --file).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # for stock_tracker.*

DEFAULT = Path(__file__).resolve().parent.parent / "stock_knowledge_graphs/paytm-fintech-growth-prospects-domain.json"
WEIGHT = {"high": 2.0, "medium": 1.2, "low": 0.6}


def load(path):
    g = json.load(open(path))
    ids = [n["id"] for n in g["nodes"]]
    return g, ids


def build(g, ids, weights=None):
    """-> list of factors {vars: [ids], table: ndarray, kind, inert: [edges]}.

    `weights` overrides the module-level WEIGHT tier table (high/medium/low
    confidence -> scalar) for this call only, so a fitting script can try
    candidate tier-weight tables without mutating the shared global -- see
    task:cf27b6fa risk 48700ef3. Defaults to WEIGHT, unchanged behaviour.
    """
    weights = WEIGHT if weights is None else weights
    parents = {i: [] for i in ids}
    for e in g["edges"]:
        parents[e["to"]].append(e)
    factors = []
    for v in ids:
        es = parents[v]
        if not es:
            factors.append({"vars": [v], "table": np.array([0.5, 0.5]), "kind": "prior", "inert": []})
            continue
        usable = [e for e in es if e.get("sign") in ("+", "-")]
        inert = [e["from"] for e in es if e not in usable]
        ps = [e["from"] for e in usable]
        w = np.array([weights.get(e.get("confidence"), 1.2) * (1 if e["sign"] == "+" else -1) for e in usable])
        k = len(usable)
        if k == 0:  # only ± parents: no determinate direction
            factors.append({"vars": [v], "table": np.array([0.5, 0.5]), "kind": "prior", "inert": inert})
            continue
        table = np.zeros((2,) * (k + 1))
        for idx in np.ndindex(*(2,) * k):
            s = np.array(idx) * 2 - 1
            p1 = 1 / (1 + np.exp(-(w @ s) / np.sqrt(k)))
            table[(1,) + idx] = p1
            table[(0,) + idx] = 1 - p1
        factors.append({"vars": [v] + ps, "table": table, "kind": "conditional", "inert": inert})
    return factors


def clamp(factors, evidence):
    out = list(factors)
    for v, x in evidence.items():
        t = np.array([1e-9, 1.0]) if x else np.array([1.0, 1e-9])
        out.append({"vars": [v], "table": t, "kind": "evidence", "inert": []})
    return out


def bp(ids, factors, iters=200, damp=0.5, tol=1e-7):
    nbr = {v: [] for v in ids}
    for fi, f in enumerate(factors):
        for pos, v in enumerate(f["vars"]):
            nbr[v].append((fi, pos))
    m_vf = {(v, fi): np.ones(2) / 2 for v in ids for fi, _ in nbr[v]}
    m_fv = dict(m_vf)
    for it in range(iters):
        delta = 0.0
        for fi, f in enumerate(factors):
            n = len(f["vars"])
            for pos, v in enumerate(f["vars"]):
                t = f["table"].copy()
                for q, u in enumerate(f["vars"]):
                    if q != pos:
                        shape = [1] * n
                        shape[q] = 2
                        t = t * m_vf[(u, fi)].reshape(shape)
                msg = t.sum(axis=tuple(a for a in range(n) if a != pos))
                msg = msg / msg.sum()
                new = damp * m_fv[(fi_key := (v, fi))] + (1 - damp) * msg
                delta = max(delta, abs(new - m_fv[fi_key]).max())
                m_fv[fi_key] = new
        for v in ids:
            for fi, _ in nbr[v]:
                msg = np.ones(2)
                for fj, _ in nbr[v]:
                    if fj != fi:
                        msg = msg * m_fv[(v, fj)]
                m_vf[(v, fi)] = msg / msg.sum()
        if delta < tol:
            break
    marg = {}
    for v in ids:
        b = np.ones(2)
        for fi, _ in nbr[v]:
            b = b * m_fv[(v, fi)]
        marg[v] = b[1] / b.sum()
    return marg, it + 1, delta


def gibbs(ids, factors, sweeps=4000, burn=500, seed=0):
    rng = np.random.default_rng(seed)
    x = {v: int(rng.integers(2)) for v in ids}
    touch = {v: [f for f in factors if v in f["vars"]] for v in ids}
    count = {v: 0 for v in ids}
    for s in range(sweeps):
        for v in ids:
            w = []
            for val in (0, 1):
                x[v] = val
                p = 1.0
                for f in touch[v]:
                    p *= f["table"][tuple(x[u] for u in f["vars"])]
                w.append(p)
            x[v] = int(rng.random() < w[1] / (w[0] + w[1]))
        if s >= burn:
            for v in ids:
                count[v] += x[v]
    return {v: count[v] / (sweeps - burn) for v in ids}


def parse_evidence(items):
    ev = {}
    for it in items or []:
        k, _, val = it.partition("=")
        if val not in ("0", "1"):
            sys.exit(f"evidence must be node=0|1, got {it!r}")
        ev[k] = int(val)
    return ev


def snapshot_admin(a):
    from stock_tracker.utils import factor_snapshots as fs
    from stock_tracker.utils.db_init import load_config
    db = fs.init_db(a.db or fs.DEFAULT_DB)
    if a.cmd == "backfill":
        n = fs.backfill_outcomes(db, lambda slug: load_config(slug)["yf_ticker"])
        print(f"updated {n} snapshot(s)")
        return
    q = "SELECT slug, as_of, p_baseline, p_target, ret_1d, ret_5d, ret_20d FROM factor_snapshots"
    args = ()
    if a.slug:
        q, args = q + " WHERE slug=?", (a.slug,)
    print(f"{'slug':10s} {'as_of':10s} {'P(target)':>9s} {'1d':>8s} {'5d':>8s} {'20d':>8s}")
    fmt = lambda r: "   -    " if r is None else f"{r*100:+7.2f}%"
    for slug, as_of, _, pt, r1, r5, r20 in db.execute(q + " ORDER BY as_of DESC", args):
        print(f"{slug:10s} {as_of:10s} {pt:9.3f} {fmt(r1)} {fmt(r5)} {fmt(r20)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "infer", "check", "snapshot", "backfill", "history"])
    ap.add_argument("--file", default=str(DEFAULT))
    ap.add_argument("-o")
    ap.add_argument("--evidence", nargs="*")
    ap.add_argument("--evidence-file", help='JSON with {"evidence": {node: {"state": 0|1}}}; --evidence overrides it')
    ap.add_argument("--target", default=None, help="default: the graph's outcome-category node")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--slug", help="stock slug for snapshots (default: first word of the graph filename)")
    ap.add_argument("--as-of", help="snapshot date (default: evidence file's as_of, else today)")
    ap.add_argument("--db", default=None, help="snapshot DB path (default: factor_snapshots.DEFAULT_DB)")
    a = ap.parse_args()

    if a.cmd in ("backfill", "history"):
        return snapshot_admin(a)
    g, ids = load(a.file)
    ev = {}
    if a.evidence_file:
        for v, d in json.load(open(a.evidence_file))["evidence"].items():
            if d["state"] not in (0, 1):
                sys.exit(f"evidence must be node state 0|1, got {v}={d['state']!r} in {a.evidence_file}")
            ev[v] = int(d["state"])
    ev.update(parse_evidence(a.evidence))
    unknown = [v for v in ev if v not in ids]
    if unknown:
        sys.exit(f"unknown node(s): {unknown}")
    target = a.target or next(n["id"] for n in g["nodes"] if n.get("category") == "outcome")
    base = build(g, ids)

    if a.cmd == "build":
        cond = [f for f in base if f["kind"] == "conditional"]
        print(f"{len(ids)} variables | {len(cond)} conditional factors | "
              f"{len(base) - len(cond)} prior factors | max arity {max(len(f['vars']) for f in base)}")
        inert = [(f["vars"][0], f["inert"]) for f in base if f["inert"]]
        print("± parents (inert):", "; ".join(f"{c}<-{','.join(p)}" for c, p in inert))
        if a.o:
            json.dump({"variables": ids, "factors": [
                {"scope": f["vars"], "kind": f["kind"], "inert_parents": f["inert"],
                 "table": f["table"].round(4).tolist()} for f in base]}, open(a.o, "w"))
            print("wrote", a.o)
        return

    p0, *_ = bp(ids, base)
    p1, iters, delta = bp(ids, clamp(base, ev))
    if a.cmd == "snapshot":
        from datetime import date
        from stock_tracker.utils import factor_snapshots as fs
        slug = a.slug or Path(a.file).name.split("-")[0]
        as_of = a.as_of or (json.load(open(a.evidence_file)).get("as_of") if a.evidence_file else None) \
            or date.today().isoformat()
        db = fs.init_db(a.db or fs.DEFAULT_DB)
        root = DEFAULT.parent.parent
        gf = Path(a.file).resolve()
        new = fs.record_snapshot(db, slug=slug, graph_file=str(gf.relative_to(root)) if root in gf.parents else str(gf),
                                 as_of=as_of, target=target, p_baseline=p0[target], p_target=p1[target],
                                 evidence=ev, marginals=p1, weights=WEIGHT, bp_residual=float(delta))
        print(f"{'stored' if new else 'already stored'}: {slug} as_of {as_of} P({target})={p1[target]:.3f}, "
              f"{len(ev)} evidence nodes")
        return
    if a.cmd == "infer":
        print(f"BP: {iters} iters, residual {delta:.1e} | evidence {ev or 'none'}")
        print(f"P({target} HIGH): baseline {p0[target]:.3f} -> {p1[target]:.3f}")
        moved = sorted((v for v in ids if v not in ev), key=lambda v: -abs(p1[v] - p0[v]))[: a.top]
        print(f"largest moves:")
        for v in moved:
            print(f"  {v:34s} {p0[v]:.3f} -> {p1[v]:.3f}  ({p1[v]-p0[v]:+.3f})")
    else:
        gb = gibbs(ids, clamp(base, ev))
        err = np.array([abs(p1[v] - gb[v]) for v in ids if v not in ev])
        print(f"BP vs Gibbs over {len(err)} free nodes: mean |diff| {err.mean():.3f}, max {err.max():.3f}")
        print(f"{target}: BP {p1[target]:.3f}  Gibbs {gb[target]:.3f}")
        for v in sorted((v for v in ids if v not in ev), key=lambda v: -abs(p1[v] - gb[v]))[:5]:
            print(f"  worst: {v:32s} BP {p1[v]:.3f}  Gibbs {gb[v]:.3f}")


if __name__ == "__main__":
    main()
