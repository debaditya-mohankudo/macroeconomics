"""scripts/dxy_gate.py: thresholds, reference choice and failure handling, with no network."""
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import dxy_gate as g  # noqa: E402

T0 = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
BASE = {"dxy": 106.4, "usd_jpy": 162.8, "fed_jan": 88.5, "fed_mar": 61.5, "ecb_mar": 48.0,
        "boj_mar": 66.0, "gap_2y": 1.83, "cot": "2026-12-21"}
LEVELS = {"dxy": ["<", 105.0], "usd_jpy": ["<", 158.0], "fed_jan": ["<", 70]}


def data(drop=(), errors=(), press=(), **inputs):
    return {"inputs": {k: v for k, v in (BASE | inputs).items() if k not in drop},
            "dates": {}, "press": list(press), "errors": list(errors)}


def row(at, levels=LEVELS):
    return {"id": 1, "recorded_at": at.isoformat(), "body": {"gate_levels": levels, "regime": "r"}}


@pytest.fixture
def con():
    c = g.connect(":memory:")
    yield c
    c.close()


@pytest.fixture
def ran(con):
    """A snapshot at T0 whose graph run finished 20 minutes later."""
    go(con, data(), T0, rows=[row(T0 - timedelta(days=1))])
    return con


ROWS = [row(T0 + timedelta(minutes=20))]


def go(con, d, now=T0 + timedelta(hours=5), rows=ROWS, **kw):
    return g.run(con, rows, now=now, collector=lambda *_: d, **kw)


def test_first_run_opens_then_quiet_run_is_unchanged(ran):
    r = go(ran, data(dxy=106.46))
    assert r["gate"] == "unchanged" and r["last_read"]["regime"] == "r"


@pytest.mark.parametrize("inputs, opens", [
    ({"dxy": 107.1}, False), ({"dxy": 107.2}, True), ({"usd_jpy": 160.3}, True), ({"usd_jpy": 164.0}, False),
    ({"fed_jan": 84.0}, False), ({"fed_jan": 83.5}, True), ({"fed_mar": 66.5}, True),
    ({"ecb_mar": 57.0}, False), ({"ecb_mar": 58.0}, True), ({"boj_mar": 56.0}, True),
    ({"gap_2y": 1.79}, False), ({"gap_2y": 1.78}, True), ({"cot": "2026-12-23"}, True)])
def test_thresholds(ran, inputs, opens):
    assert go(ran, data(**inputs))["gate"] == ("open" if opens else "unchanged")


def test_only_a_completed_graph_run_moves_the_reference(ran):
    drift = [go(ran, data(dxy=p), T0 + timedelta(hours=h))["gate"] for h, p in ((4, 106.8), (8, 107.1), (12, 107.3))]
    assert drift == ["unchanged", "unchanged", "open"]
    rows = [row(T0 + timedelta(hours=12, minutes=30)), *ROWS]
    assert go(ran, data(dxy=107.3), T0 + timedelta(hours=16), rows)["gate"] == "unchanged"


def test_a_row_long_after_the_snapshot_does_not_count(ran):
    assert go(ran, data(), rows=[row(T0 + timedelta(hours=4))])["compared_with"] is None


def test_falsifier_opens_on_a_small_crossing_and_only_once(con):
    go(con, data(dxy=105.1), T0)
    r = go(con, data(dxy=104.9), T0 + timedelta(hours=4))
    assert r["gate"] == "open" and "falsifier: dxy 104.9 < 105.0" in r["reasons"]
    rows = [row(T0 + timedelta(hours=4, minutes=30)), *ROWS]
    assert go(con, data(dxy=104.8), T0 + timedelta(hours=8), rows)["gate"] == "unchanged"


def test_failed_input_is_incomplete_and_still_compares_later(ran):
    assert go(ran, data(drop=["gap_2y"], errors=["gap_2y: timeout"]))["gate"] == "incomplete"
    # a run finished while gap_2y was down keeps the older 1.83 as its reference
    rows = [row(T0 + timedelta(hours=5, minutes=30)), *ROWS]
    assert "gap_2y: 1.83 -> 1.7" in go(ran, data(gap_2y=1.70), T0 + timedelta(hours=9), rows)["reasons"]


def test_a_move_opens_even_if_another_input_failed(ran):
    assert go(ran, data(drop=["gap_2y"], errors=["x"], dxy=108.0))["gate"] == "open"


def test_missing_falsifier_levels_are_incomplete(ran):
    assert go(ran, data(), rows=[row(T0 + timedelta(minutes=20), None)])["gate"] == "incomplete"


def test_release_opens_and_an_empty_calendar_is_reported(ran):
    r = go(ran, data(), datetime(2027, 1, 8, 14, 0, tzinfo=timezone.utc))
    assert "released: Dec jobs report" in r["reasons"]
    assert any("EVENTS ran out" in e for e in go(ran, data(), datetime(2028, 1, 1, tzinfo=timezone.utc))["errors"])


@pytest.mark.parametrize("title, opens", [
    ("Japan intervened to support the yen, finance ministry says", True),
    ("Trump signs executive order on Federal Reserve", True),
    ("Trump fires Fed governor", True),
    ("Euro set for worst year since 2015; yen on intervention watch", False),
    ("Yen past 162 per dollar: will Tokyo intervene again?", False),
    ("Trump calls Federal Reserve biggest and most dangerous enemy", False)])
def test_headlines_need_an_act_and_five_outlets(ran, title, opens):
    press = [(T0 + timedelta(hours=1, minutes=i), f"{title} {i}x", f"outlet {i}") for i in range(5)]
    assert go(ran, data(press=press))["gate"] == ("open" if opens else "unchanged")
    assert go(ran, data(press=press[:4]))["gate"] == "unchanged"


def test_force_opens(ran):
    assert go(ran, data(), force=True)["reasons"] == ["requested"]


@pytest.mark.parametrize("gate, full", [("unchanged", False), ("incomplete", False), ("open", True), (None, True)])
def test_wrapper_prints_the_heavy_preflight_only_when_open(tmp_path, gate, full):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "dxy_preflight.sh").write_text((ROOT / "scripts/dxy_preflight.sh").read_text())
    (scripts / "graph_preflight.sh").write_text("#!/bin/bash\necho HEAVY\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "uv").write_text(f"#!/bin/bash\necho ' \"gate\": \"{gate}\",'\n" if gate else "#!/bin/bash\nexit 1\n")
    for f in (scripts / "dxy_preflight.sh", scripts / "graph_preflight.sh", fake / "uv"):
        f.chmod(0o755)
    out = subprocess.run([scripts / "dxy_preflight.sh"], capture_output=True, text=True,
                         env={"PATH": f"{fake}:/usr/bin:/bin"}).stdout
    assert ("HEAVY" in out) is full


def test_default_db_path_is_expanded(monkeypatch):
    monkeypatch.delenv("DXY_GATE_DB", raising=False)
    monkeypatch.setattr(g.home, "data_path", lambda n: f"~/x/{n}")
    assert g.db_path() == Path.home() / "x" / "dxy_gate.db"
