"""Run boundaries in scripts/skill_read_cost.py, on synthetic transcripts."""
import json

import pytest

from scripts import skill_read_cost as src

SKILL = "gold-price-action"
SHOW = "uv run python -m stock_tracker.utils.watch_next_store show x.json"


def user(text, kind="human", **extra):
    origin = {"kind": kind} if kind else None
    return {"type": "user", "timestamp": "2026-12-24T10:00:00Z", "origin": origin,
            "message": {"content": text}, **extra}


def command(skill=SKILL):
    return user(f"<command-message>{skill}</command-message> <command-name>/{skill}</command-name>")


def call(id_, name, **inp):
    return {"type": "assistant", "timestamp": "2026-12-24T10:00:01Z",
            "message": {"content": [{"type": "tool_use", "id": id_, "name": name, "input": inp}]}}


def result(id_, size, **extra):
    return {"type": "user", "timestamp": "2026-12-24T10:00:02Z",
            "message": {"content": [{"type": "tool_result", "tool_use_id": id_, "content": "x" * size, **extra}]}}


def blob(row):
    """The untimestamped replay of a message that Claude Code also writes."""
    return {"type": "api-request-blob", "hash": "h", "message": row["message"]}


@pytest.fixture
def scan(tmp_path, monkeypatch):
    def run(*rows):
        d = tmp_path / ".claude" / "projects" / "-x-stock-tracker-mcp"
        d.mkdir(parents=True)
        (d / "s.jsonl").write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows))
        monkeypatch.setenv("HOME", str(tmp_path))
        return src.scan()
    return run


def test_replayed_rows_do_not_start_a_second_run(scan):
    runs = scan(command(), blob(command()), call("a", "Bash", command=SHOW), result("a", 100))
    assert [(r["ts"], dict(r["reads"])) for r in runs] == [("2026-12-24", {"watch_next_full": 100})]


def test_reads_after_the_next_prompt_are_follow_up(scan):
    [run] = scan(command(), call("a", "Bash", command=SHOW), result("a", 100),
                 user("change the other skills too"), call("b", "Bash", command=SHOW), result("b", 900))
    assert run["reads"]["watch_next_full"] == 100
    assert run["follow_up"]["watch_next_full"] == 900


@pytest.mark.parametrize("row", [
    user("continue"),
    user("Base directory for this skill: /x", kind=None, isMeta=True),
    user("[Request interrupted by user]", kind=None),
    user("<task-notification> done", kind="task-notification"),
])
def test_rows_that_do_not_end_a_run(scan, row):
    [run] = scan(command(), row, call("a", "Bash", command=SHOW), result("a", 100))
    assert run["reads"]["watch_next_full"] == 100


def test_plain_prompt_without_origin_ends_a_run(scan):
    [run] = scan(command(), user("what about silver", kind=None), call("a", "Bash", command=SHOW), result("a", 100))
    assert not run["reads"] and run["follow_up"]["watch_next_full"] == 100


def test_declined_skill_call_is_not_a_run(scan):
    assert scan(call("s", "Skill", skill=SKILL), result("s", 10, is_error=True)) == []


def test_late_result_is_charged_to_the_run_that_asked(scan):
    first, second = scan(command(), call("a", "Bash", command=SHOW), command("silver-price-action"), result("a", 100))
    assert first["reads"]["watch_next_full"] == 100 and not second["reads"]
