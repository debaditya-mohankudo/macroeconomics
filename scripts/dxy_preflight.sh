#!/bin/bash
# Injected into the dxy-rise-odds-signals SKILL.md: the gate, then the full pre-flight only if it is open.
# A gate that crashes counts as open, so a bug here costs tokens and never hides a move.
# Usage: dxy_preflight.sh [--force]
cd "$(dirname "$0")/.." || exit 0
echo "### Gate"
if out=$(uv run --quiet python scripts/dxy_gate.py "$@" 2>&1); then
  printf '%s\n' "$out"
  case "$out" in
    *'"gate": "unchanged"'*|*'"gate": "incomplete"'*) exit 0 ;;
  esac
else
  printf '%s\n' "$out" | tail -5
  echo "GATE FAILED: treat as open"
fi
exec scripts/graph_preflight.sh dxy-rise-signal DXY_OUTLOOK 'dxy|dollar'
