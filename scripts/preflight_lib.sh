# Shared by graph_preflight.sh and stock_preflight.sh; sourced, not run.
step() { echo; echo "### $1"; shift; "$@" 2>&1 || echo "FAILED (rc=$?): run this step by hand"; }
# The formatters run under uv (project rule: never the system python3).
fmt() { uv run --quiet python scripts/preflight_fmt.py "$@"; }
day() { fmt day "$1"; }
events() {
  local out
  out=$(mac calendar list_events --calendar market-watch "$@") || return
  printf '%s' "$out" | fmt events
}
