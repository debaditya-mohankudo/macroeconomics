#!/bin/bash
# Pre-flight injected into SKILL.md. Usage: preflight.sh "<slug> [anything else]"
# Always exits 0 so the skill still loads.
cd "$(dirname "$0")/.." || exit 0
PY() { python3 scripts/run.py "$@"; }

read -r SLUG _ <<<"$1"
# First, alone: what setup needs from the user must reach this output.
PY -c 1 2>&1 || { echo "FAILED: could not set up the Python environment"; exit 0; }
CFG_DIR=$(PY -m stock_tracker.utils.home) || { echo "FAILED: could not set up the Python environment"; exit 0; }
if ! [[ "$SLUG" =~ ^[A-Za-z0-9_-]+$ && -f "$CFG_DIR/$SLUG.json" ]]; then
  echo "No config for slug '$SLUG'. Configs in $CFG_DIR:"
  ls "$CFG_DIR" | sed 's/\.json$//' | tr '\n' ' '
  echo
  exit 0
fi

step() { echo; echo "### $1"; shift; "$@" 2>&1 || echo "FAILED (rc=$?): run this step by hand"; }
walk() {
  PY -c 'import json,sys
from stock_tracker.utils.run_walker import next_step
r=next_step(sys.argv[1],["step_0","step_1"])
n=r.get("next")
if n: r["next"]={k:n[k] for k in ("id","label","state","mcp_tool","doc_ref") if n.get(k)}
r.pop("status")
print(json.dumps(r,separators=(",",":")))' "$SLUG"
}

step "Investor block (the report opens with this)" PY -m stock_tracker.utils.investor_view "$SLUG"
step "Prior state (steps 0-1)" PY -m stock_tracker.utils.db_init "$SLUG" --brief
step "next_step after 0-1" walk
step "Company graph (Step 3d)" PY -m stock_tracker.utils.company_graph status "$SLUG"
echo; echo "### Live block"
PY -m stock_tracker.utils.live_store show "$SLUG" 2>/dev/null || echo "(none yet: first run for this stock)"
exit 0
