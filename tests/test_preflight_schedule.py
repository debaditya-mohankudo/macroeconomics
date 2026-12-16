"""preflight_fmt.schedule: one line per job of a skill, from `mac schedule due` / `list`."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "preflight_fmt", Path(__file__).resolve().parent.parent / "scripts" / "preflight_fmt.py"
)
fmt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fmt)

JOBS = [
    {"key": "a-daily", "skill": "a", "status": "active", "next_due": "2026-12-16", "gate": "date",
     "last_run": None, "last_result": None, "browser": False},
    {"key": "b-nsdl", "skill": "b", "status": "active", "next_due": "2026-12-19", "gate": "confirm",
     "last_run": "2026-12-05", "last_result": "ok", "browser": True},
]
DUE = [{"key": "a-daily", "state": "runnable", "reason": "date reached"}]


def _run(monkeypatch, capsys, skill):
    monkeypatch.setattr(fmt, "_mac_json", lambda *a: DUE if "due" in a else JOBS)
    fmt.schedule(skill)
    return capsys.readouterr().out


def test_runnable_job(monkeypatch, capsys):
    out = _run(monkeypatch, capsys, "a")
    assert "a-daily  runnable (date reached)" in out and "b-nsdl" not in out


def test_not_due_browser_job_with_last_run(monkeypatch, capsys):
    out = _run(monkeypatch, capsys, "b")
    assert "not due until 2026-12-19" in out
    assert "last run 2026-12-05: ok" in out and "never start unprompted" in out


def test_skill_without_job(monkeypatch, capsys):
    assert "no schedule job for z" in _run(monkeypatch, capsys, "z")
