"""Formatters for the injected pre-flights (graph_preflight.sh, stock_preflight.sh).

Each subcommand prints a short, filtered view so the pre-flight carries signal,
not dumps (docs/review/2026-12-06-graph-runs-review.md, items 1 and 3):

  day N                    today + N days, ISO
  events                   stdin: `mac calendar list_events` JSON -> one line per event
  freshness                stdin: `mac graph_metrics freshness --stale-only` JSON -> one line per node/as_of
  question STEM...         each graph's question: meta.goal or frame, plus meta.how_to_read
  memory TOPIC             memory hits whose slug matches TOPIC (a regex); one search per term
  reminders TOPIC          stdin: `mac reminders list` JSON -> due within 30 days or overdue;
                           TOPIC matches print with notes; others only when >48h overdue (marked DELETE)
  schedule SKILL           this skill's jobs from `mac schedule due --no-probe` / `list`: runnable, waiting
                           (with the reason) or not yet due (with next_due)

Run through `uv run python` (project rule: never the system interpreter).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VALUE_CHARS = 400      # per how_to_read entry; the full text is one jq away
FRAME_CHARS = 500
MEMORY_MAX = 10
REMINDER_DAYS = 30
OVERDUE_HOURS = 48


def _clip(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n] + " …"


def day(n: str) -> None:
    print(dt.date.today() + dt.timedelta(int(n)))


def events() -> None:
    ev = json.load(sys.stdin)
    for e in ev:
        print(e["start"][:16], " ".join(e["title"].split()))
    if not ev:
        print("(no events)")


def freshness() -> None:
    r = json.load(sys.stdin)
    rows = r.get("entries", [])
    print(f"{r.get('stale_count', 0)} stale series; expected as_of {r.get('expected')}")
    for e in rows:
        print(f"{e['as_of']}  {e['node_id']}: {', '.join(e['metrics'])}")
    print("A series no run updates any more: mac graph_metrics set_cadence <node> <metric> retired")


def question(*stems: str) -> None:
    for stem in stems:
        path = ROOT / "ontology" / f"{stem}-domain.json"
        meta = json.loads(path.read_text()).get("meta", {})
        print(f"-- {path.name} --")
        if meta.get("goal"):
            print("goal:", _clip(meta["goal"], FRAME_CHARS))
        elif meta.get("frame"):
            print("frame:", _clip(meta["frame"], FRAME_CHARS))
        if meta.get("terminal"):
            print("terminal:", meta["terminal"])
        guide = meta.get("how_to_read") or meta.get("checks")
        key = "how_to_read" if meta.get("how_to_read") else "checks"
        if not guide:
            print("(no meta.how_to_read)")
            continue
        clipped = False
        for k, v in guide.items():
            text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            clipped |= len(" ".join(text.split())) > VALUE_CHARS
            print(f"{key}.{k}:", _clip(text, VALUE_CHARS))
        if clipped:
            print(f"(clipped; whole: jq .meta.{key} ontology/{path.name})")


def memory(topic: str) -> None:
    pat = re.compile(topic, re.I)
    hits: dict[str, dict] = {}
    other = 0
    for term in topic.split("|"):
        out = subprocess.run(["mac", "memory", "search", term], capture_output=True, text=True, check=True)
        for r in json.loads(out.stdout)["results"]:
            if r["name"] in hits:
                continue
            if pat.search(r["name"]):
                hits[r["name"]] = r
            else:
                other += 1
    rows = sorted(hits.values(), key=lambda r: r["updated"], reverse=True)
    print(f"{len(rows)} slug match(es) for /{topic}/ ({other} body-only hits hidden); read one with: mac memory get <name>")
    for r in rows[:MEMORY_MAX]:
        print(r["name"], r["type"], r["updated"])
    if len(rows) > MEMORY_MAX:
        print(f"... {len(rows) - MEMORY_MAX} older")


def _due(text: str | None) -> dt.datetime | None:
    # "Monday, 7 December 2026 at 18:45:00"
    if not text:
        return None
    try:
        return dt.datetime.strptime(text.split(", ", 1)[1], "%d %B %Y at %H:%M:%S")
    except (IndexError, ValueError):
        return None


def reminders(topic: str) -> None:
    pat = re.compile(topic, re.I)
    now = dt.datetime.now()
    horizon = now + dt.timedelta(days=REMINDER_DAYS)
    mine, overdue, others, later, undated = [], [], 0, 0, 0
    for r in json.load(sys.stdin):
        if r.get("completed"):
            continue
        due = _due(r.get("dueDate"))
        if due is None:
            undated += 1
            continue
        if due > horizon:
            later += 1
            continue
        tag = "DELETE (>48h overdue) " if now - due > dt.timedelta(hours=OVERDUE_HOURS) else ""
        line = f"{tag}{due:%Y-%m-%d %H:%M} {r['title']}  [{r['id'].rsplit('/', 1)[-1]}]"
        if pat.search(f"{r['title']} {r.get('notes') or ''}"):
            mine.append(line + (f"\n    {_clip(r['notes'], 300)}" if r.get("notes") else ""))
        elif tag:
            overdue.append(line)
        else:
            others += 1
    print(f"This graph (/{topic}/):")
    print("\n".join(mine) if mine else "(none)")
    if overdue:
        print("Other graphs/stocks, overdue:")
        print("\n".join(overdue))
    print(f"({others} other open within {REMINDER_DAYS} days, {later} later, {undated} undated: not shown)")
    print("Delete id: mac reminders delete x-apple-reminder://<id>")


def _mac_json(*args: str) -> list[dict]:
    out = subprocess.run(["mac", *args], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def schedule(skill: str) -> None:
    """One line per job of SKILL. --no-probe: the amfi_file gate is not probed here."""
    due = {j["key"]: j for j in _mac_json("schedule", "due", "--no-probe")}
    jobs = [j for j in _mac_json("schedule", "list") if j["skill"] == skill and j["status"] == "active"]
    if not jobs:
        print(f"no schedule job for {skill}")
        return
    for j in jobs:
        d = due.get(j["key"])
        if d is None:
            state = f"not due until {j['next_due']}"
        else:
            state = f"{d['state']} ({d['reason']})"
        last = f"last run {j['last_run']}: {j['last_result']}" if j["last_run"] else "never recorded"
        flags = " [browser: never start unprompted]" if j["browser"] else ""
        print(f"{j['key']}  {state}; gate={j['gate']}; {last}{flags}")
    print("Nothing runnable = no new release; stop unless the user asks for the cash rows only. "
          "Waiting on a confirm gate: ask the user, then `mac schedule confirm <key>`.")


def main(argv: list[str]) -> None:
    cmds = {"schedule": schedule, "day": day, "events": events, "freshness": freshness, "question": question, "memory": memory, "reminders": reminders}
    if not argv or argv[0] not in cmds:
        sys.exit(f"usage: preflight_fmt.py {{{'|'.join(cmds)}}} ...")
    cmds[argv[0]](*argv[1:])


if __name__ == "__main__":
    main(sys.argv[1:])
