"""Measure the procedural read cost of skill runs from Claude Code transcripts.

Scans ~/.claude/projects/*stock-tracker-mcp*/*.jsonl. A skill run starts at a
Skill tool call or a `/<skill>` user command for one of this repo's skills and
runs until the next one. Within a run it sums the tool-result bytes of every
read of a procedural doc (Read tool, or a Bash cat/sed/head/tail on the file)
and of every `watch_next_store show` call, bucketed by doc.

    uv run python scripts/skill_read_cost.py [--since YYYY-MM-DD] [--json]

CLAUDE.md is loaded by the harness, not read by a tool, so it is reported as
its current file size: a fixed cost added to every session.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = sorted(p.parent.name for p in (REPO / ".claude" / "skills").glob("*/SKILL.md"))

# Bucket name -> regex matched against a Read path or a Bash command.
DOCS = {
    "graph_run_protocol": r"graph_run_protocol\.md",
    "protocol_card": r"graph_run_card\.md",
    "methodology": r"docs/methodology/\d\d-[\w-]+\.md",
    "skill_md": r"skills/[\w-]+/SKILL\.md",
    "stock_tracker_domain": r"stock-tracker-domain\.json",
    "claude_md_read": r"CLAUDE\.md",
    "ontology_readme": r"ontology/README\.md",
}
WN_BUCKETS = ("watch_next_full", "watch_next_brief", "watch_next_partial")
WATCH_NEXT = re.compile(r"watch_next_store\s+(show\b|history\b.*--node\b)")
WN_PARTIAL = re.compile(r"--(keys|since|dates|node)\b")
READ_CMD = re.compile(r"\b(cat|sed|head|tail|less|bat)\b")
LINE_MARKERS = ('"tool_use"', '"tool_result"', "command-name")  # cheap pre-filter before json.loads
START_CMD = re.compile(r"<command-name>/([\w:-]+)</command-name>")


def _bucket_read(path: str) -> str | None:
    for name, rx in DOCS.items():
        if re.search(rx, path):
            return name
    return None


def _bucket_bash(cmd: str) -> str | None:
    if WATCH_NEXT.search(cmd):
        if "--brief" in cmd:
            return "watch_next_brief"
        return "watch_next_partial" if WN_PARTIAL.search(cmd) else "watch_next_full"
    if not READ_CMD.search(cmd):
        return None
    return _bucket_read(cmd)


def _result_len(content) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(b.get("text", "")) for b in content if isinstance(b, dict))
    return 0


def scan(since: str = "") -> list[dict]:
    runs: list[dict] = []
    files = glob.glob(os.path.expanduser("~/.claude/projects/*stock-tracker-mcp*/*.jsonl"))
    for f in files:
        cur: dict | None = None
        pending: dict[str, str] = {}  # tool_use_id -> bucket; popped when its result lands
        seen_use: set[str] = set()    # transcripts repeat streamed tool_use blocks

        def start(skill: str, ts: str) -> dict:
            run = {"skill": skill, "ts": ts[:10], "file": f, "reads": defaultdict(int)}
            runs.append(run)
            return run

        if since and datetime.fromtimestamp(os.path.getmtime(f)).strftime("%Y-%m-%d") < since:
            continue
        with open(f, errors="replace") as fh:
            lines = [ln for ln in fh if any(m in ln for m in LINE_MARKERS)]
        for line in lines:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts = d.get("timestamp", "")
            if since and ts and ts[:10] < since:
                continue
            content = (d.get("message") or {}).get("content")
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            if not isinstance(content, list):
                continue
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    m = START_CMD.search(b.get("text", ""))
                    if m and m.group(1) in SKILLS:
                        cur = start(m.group(1), ts)
                elif b.get("type") == "tool_use" and b.get("id") not in seen_use:
                    seen_use.add(b["id"])
                    inp = b.get("input") or {}
                    if b["name"] == "Skill" and inp.get("skill") in SKILLS:
                        cur = start(inp["skill"], ts)
                        continue
                    bucket = None
                    if b["name"] == "Read":
                        bucket = _bucket_read(inp.get("file_path", ""))
                    elif b["name"] == "Bash":
                        bucket = _bucket_bash(inp.get("command", ""))
                    if bucket and cur is not None:
                        pending[b["id"]] = bucket
                elif b.get("type") == "tool_result":
                    bucket = pending.pop(b.get("tool_use_id"), None)
                    if bucket:
                        cur["reads"][bucket] += _result_len(b.get("content"))
    return runs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    runs = scan(a.since)
    by_skill: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        by_skill[r["skill"]].append(r)
    buckets = list(DOCS) + list(WN_BUCKETS)
    out = {"claude_md_bytes": (REPO / "CLAUDE.md").stat().st_size, "skills": {}}
    for s, rs in sorted(by_skill.items()):
        n = len(rs)
        avg = {k: round(sum(r["reads"].get(k, 0) for r in rs) / n) for k in buckets}
        avg = {k: v for k, v in avg.items() if v}
        out["skills"][s] = {"runs": n, "avg_bytes": avg, "avg_total": sum(avg.values())}
    if a.json:
        print(json.dumps(out, indent=2))
        return
    print(f"CLAUDE.md (every session): {out['claude_md_bytes']} bytes")
    print(f"{'skill':28} {'runs':>4} {'avg read/run':>12}  breakdown")
    for s, v in out["skills"].items():
        bd = ", ".join(f"{k}={b}" for k, b in sorted(v["avg_bytes"].items(), key=lambda x: -x[1]))
        print(f"{s:28} {v['runs']:>4} {v['avg_total']:>12}  {bd}")


if __name__ == "__main__":
    main()
