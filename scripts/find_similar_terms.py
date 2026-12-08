#!/usr/bin/env python3
"""
Scan node ids across ontology/stock_knowledge_graphs JSON files for
likely same-concept-different-id duplicates -- the case merge_graphs.py's
dedupe-by-id doesn't catch (it only merges nodes that already share an
identical id).

Method: split each id on "_" into a token set and rank pairs by Jaccard
similarity of those token sets. This is noisier at low thresholds because
of an intentional convention in this repo -- per-sector/per-company nodes
that reuse a base id with a suffix (credit_deposit_ratio_sector,
analyst_consensus_it, ...) -- so pairs whose only difference is a known
suffix/prefix token are filtered out by default.

This is a manual, occasional check, not a maintained index: run it before
adding a new graph, or when suspicious of drift, then read the flagged
pairs' definitions yourself -- most will turn out to be legitimately
distinct concepts at a different level (company vs sector, metric vs the
regulatory threshold it's measured against), not real duplicates.

Usage:
    python3 scripts/find_similar_terms.py ontology/*.json stock_knowledge_graphs/*.json
    python3 scripts/find_similar_terms.py ontology/*.json --threshold 0.5
"""

import argparse
import sys
from itertools import combinations
from pathlib import Path

from merge_graphs import merge_graphs

# Suffix/prefix tokens for the repo's known per-sector / per-company node
# convention. A candidate pair whose only token-set difference is drawn
# from this set is treated as an intentional variant, not a duplicate.
KNOWN_SCOPE_TOKENS = {
    "sector", "metal", "jewellery", "banking", "it", "nbfc", "realty",
    "fmcg", "chem", "chemicals", "auto", "gold",
    "tcs", "icici", "hdfc", "apple", "aapl", "lulu", "vsxy", "paytm",
    "happstmnds", "china", "india", "us",
}


def find_similar(node_ids: list[str], threshold: float) -> list[tuple[float, str, str, set[str]]]:
    tokens = {i: set(i.split("_")) for i in node_ids}
    results = []
    for a, b in combinations(node_ids, 2):
        ta, tb = tokens[a], tokens[b]
        inter = ta & tb
        if not inter:
            continue
        sym_diff = ta ^ tb
        if sym_diff and sym_diff <= KNOWN_SCOPE_TOKENS:
            continue  # intentional per-sector/per-company suffix variant
        jaccard = len(inter) / len(ta | tb)
        if jaccard >= threshold:
            results.append((jaccard, a, b, inter))
    results.sort(reverse=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path, help="graph JSON files to scan")
    parser.add_argument("--threshold", type=float, default=0.66, help="minimum Jaccard similarity to report (default 0.66)")
    args = parser.parse_args()

    for f in args.files:
        if not f.exists():
            print(f"File not found: {f}", file=sys.stderr)
            sys.exit(1)

    combined = merge_graphs(args.files)
    node_ids = [n["id"] for n in combined["nodes"]]
    results = find_similar(node_ids, args.threshold)

    if not results:
        print(f"No candidate pairs found at threshold {args.threshold} across {len(node_ids)} node ids.")
        return

    print(f"{len(results)} candidate pair(s) at threshold {args.threshold} -- check each pair's definition before assuming duplication:")
    for jaccard, a, b, shared in results:
        print(f"  {jaccard:.2f}  {a:40s} <-> {b:40s}  shared={sorted(shared)}")


if __name__ == "__main__":
    main()
