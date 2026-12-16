#!/bin/bash
# Pre-flight (writes only the vault_log index) for a living-graph run (docs/graph_run_card.md §0-§1),
# injected into a SKILL.md.
# Usage: graph_preflight.sh <stem[,stem2]> <vault-note-pattern> <topic-regex> [--plug-heads] [--schedule=<skill>]
#   stem         graph file stem(s) without -domain.json; a two-graph skill passes both, comma-separated
#   topic-regex  matched against memory slugs and reminder text, e.g. 'gold|metals'
#   --plug-heads prints only the plug-status dates (for plug mentions that run to many KB)
#   --schedule=<skill> adds a step listing that skill's `mac schedule` jobs (runnable / waiting / not due)
# Always exits 0: a failed step prints FAILED so the skill still loads.
cd "$(dirname "$0")/.." || exit 0
. scripts/preflight_lib.sh
IFS=, read -ra STEMS <<< "$1"
PATTERN="$2"
TOPIC="$3"
HEADS=""
SCHEDULE_SKILL=""
for flag in "${@:4}"; do
  case "$flag" in
    --plug-heads) HEADS=--plug-heads ;;
    --schedule=*) SCHEDULE_SKILL="${flag#--schedule=}" ;;
  esac
done
notes() {
  mac vault_log scan >/dev/null || return
  local out
  out=$(mac vault_log recent --days 7 --kind created --limit 1000) || return
  printf '%s\n' "$out" | tr '}' '\n' | /usr/bin/grep -o -- "\"ts\": \"[^\"]*\".*\"path\": \"[^\"]*$PATTERN[^\"]*\"" \
    | sed -E 's/"ts": "([^"]*)".*"path": "([^"]*)"/\1  \2/' | tail -4
  return 0
}
# Captured first so a failed status still reaches step().
plugs() {
  local out
  out=$(uv run python scripts/merge_graphs.py "ontology/$1-domain.json" --plug-status --dead-after-days 21 --brief) || return
  if [ "$HEADS" = --plug-heads ]; then
    printf '%s\n' "$out" | /usr/bin/grep -E '^(===|-- plugs)|owner watch_next dated'
  else printf '%s\n' "$out"; fi
}
freshness() {
  local out
  out=$(mac graph_metrics freshness --graph-file "$1-domain.json" --stale-only) || return
  printf '%s' "$out" | fmt freshness
}
reminders() {
  local out
  out=$(mac reminders list --list market-watch-reminders) || return
  printf '%s' "$out" | fmt reminders "$TOPIC"
}
[ -n "$SCHEDULE_SKILL" ] && step "Schedule: jobs for $SCHEDULE_SKILL (due, waiting or not yet due)" fmt schedule "$SCHEDULE_SKILL"
step "Vault notes, last 7 days (none listed = no note)" notes
step "Question: what this run answers (score the prior falsifier against it first)" fmt question "${STEMS[@]}"
for s in "${STEMS[@]}"; do
  step "Prior watch_next row, $s (--brief)" uv run python -m stock_tracker.utils.watch_next_store show "$s-domain.json" --brief
done
step "Memory (slug matches /$TOPIC/)" fmt memory "$TOPIC"
for s in "${STEMS[@]}"; do
  step "Plug status, $s (owners over 21 days DEAD)" plugs "$s"
  step "Freshness, $s (stale only)" freshness "$s"
done
step "market-watch, next 7 days" events "$(fmt day 0)" "$(fmt day 7)"
step "Reminders, next 30 days and overdue" reminders
