#!/bin/bash
# Pre-flight for a /stock-tracker run, injected into its SKILL.md.
# Usage: stock_preflight.sh "<slug> [anything else]"
# Always exits 0 so the skill still loads. Writes: db_init creates a missing DB,
# vault_log scan refreshes its index. update_run is deliberately not run here.
cd "$(dirname "$0")/.." || exit 0
. scripts/preflight_lib.sh

read -r SLUG _ <<<"$1"
CFG_DIR=$(uv run --quiet python -m stock_tracker.utils.home) || CFG_DIR=stock_tracker/configs
CFG="$CFG_DIR/$SLUG.json"
if ! [[ "$SLUG" =~ ^[A-Za-z0-9_-]+$ && -f "$CFG" ]]; then
  echo "Pre-flight skipped: no config for slug '$SLUG'. Pick one of:"
  ls "$CFG_DIR" | sed 's/\.json$//' | tr '\n' ' '
  echo; echo "Then run: scripts/stock_preflight.sh <slug>"
  exit 0
fi

field() {
  python3 -c 'import json,sys
v=json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."): v=(v or {}).get(k)
print(v or "")' "$CFG" "$1"
}
walk() {
  uv run python -c 'import json,sys
from stock_tracker.utils.run_walker import next_step
r=next_step(sys.argv[1],["step_0","step_1"])
n=r.get("next")
if n: r["next"]={k:n[k] for k in ("id","label","state","mcp_tool","doc_ref") if n.get(k)}
r.pop("status")
print(json.dumps(r,separators=(",",":")))' "$SLUG"
}
notes() {
  mac vault_log scan >/dev/null || return
  local out
  out=$(mac vault_log recent --days 7 --kind created --limit 1000) || return
  printf '%s\n' "$out" | tr '}' '\n' | /usr/bin/grep -F -- "$VDIR/" | sed 's/.*"path": "//; s/".*//' | tail -8
  return 0
}

step "Investor block (the report opens with this)" uv run python -m stock_tracker.utils.investor_view "$SLUG"
step "Prior state (--brief; covers steps 0-1)" uv run python -m stock_tracker.utils.db_init "$SLUG" --brief
step "next_step after 0-1 (no term context; later calls carry it)" walk
step "Live block" uv run python -m stock_tracker.utils.live_store show "$SLUG"
KG=$(field knowledge_graph)
[ -n "$KG" ] && step "Knowledge graph watch_next (--brief)" uv run python -m stock_tracker.utils.watch_next_store show "$(basename "$KG")" --brief
VDIR=$(field vault_notes.dir)
[ -n "$VDIR" ] && step "Vault notes created in $VDIR, last 7 days (run note pattern: $(field vault_notes.run_note_pattern))" notes
step "market-watch, next 7 days" events "$(day 0)" "$(day 7)"
step "Reminders" mac reminders list --list market-watch-reminders
exit 0
