"""graph_metrics command line: the --json contract `mac graph_metrics` parses, and the
text form it must leave unchanged (task:a7ff9fc6)."""
import json

import pytest

from stock_tracker.utils import graph_metrics as gm


def run(capsys, tmp_path, *argv):
    gm.main(["--db", str(tmp_path / "m.db"), *argv])
    return capsys.readouterr().out


def run_json(capsys, tmp_path, *argv):
    out = run(capsys, tmp_path, "--json", *argv)
    lines = out.splitlines()
    assert len(lines) == 1, out  # the wrapper parses the last line: nothing else may print
    return json.loads(lines[0])


FED_REPORT = {"rows": 3, "failed": ["fred DGS10: down"], "safari": {"DGS10": "2026-10-06"}}


@pytest.fixture
def fake_fed(monkeypatch):
    monkeypatch.setitem(gm.LOADERS, "load-fed", lambda con, start: dict(FED_REPORT))


def test_loader_json_carries_failures_and_a_ready_to_run_safari_handoff(capsys, tmp_path, fake_fed):
    rep = run_json(capsys, tmp_path, "load-fed")
    assert rep["cmd"] == "load-fed" and rep["rows"] == 3
    assert rep["failed"] == ["fred DGS10: down"]
    s = rep["safari"]
    assert s["navigate"] == gm.FRED_PAGE
    assert s["js"] == gm.fred_safari_js({"DGS10": "2026-10-06"})
    assert s["series"] == {"DGS10": "2026-10-06"} and s["poll"]


def test_loader_with_nothing_to_hand_off_has_null_safari(capsys, tmp_path, monkeypatch):
    monkeypatch.setitem(gm.LOADERS, "load-fed", lambda con, start: {"rows": 0, "failed": [], "safari": {}})
    assert run_json(capsys, tmp_path, "load-fed")["safari"] is None


def test_loader_text_form_is_unchanged(capsys, tmp_path, fake_fed):
    js = gm.fred_safari_js({"DGS10": "2026-10-06"})
    assert run(capsys, tmp_path, "load-fed").splitlines() == [
        "fed: 3 rows",
        "  FAILED fred DGS10: down",
        f"  SAFARI FALLBACK: safari__navigate {gm.FRED_PAGE}, then safari__js:",
        "    " + js,
        "  poll safari__js \"window.__fred||'pending'\", save the JSON, then: ingest-fred <file>",
    ]


def test_dated_and_bare_latest_values_both_become_objects(capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(gm, "load_treasury_par", lambda con, start: {
        "rows": 2, "failed": [], "latest": {"par_10y": ("2026-11-05", 4.84)}})
    monkeypatch.setattr(gm, "load_kalshi", lambda con, event: {
        "rows": 1, "failed": [], "latest": {"dec09_hike_prob_kalshi": 77.0}})
    assert run_json(capsys, tmp_path, "load-treasury-par")["latest"] == {
        "par_10y": {"as_of": "2026-11-05", "value": 4.84}}
    k = run_json(capsys, tmp_path, "load-kalshi", "--event", "EV")
    assert k["latest"] == {"dec09_hike_prob_kalshi": {"value": 77.0}} and k["event"] == "EV"
    assert run(capsys, tmp_path, "load-treasury-par").splitlines() == [
        "treasury-par: 2 rows", "  par_10y  2026-11-05  4.84"]
    assert run(capsys, tmp_path, "load-kalshi", "--event", "EV").splitlines() == [
        "kalshi EV: 1 rows", "  dec09_hike_prob_kalshi        77.0%"]


def test_a_raising_command_still_prints_one_json_object_and_exits_1(capsys, tmp_path):
    with pytest.raises(SystemExit) as e:
        run(capsys, tmp_path, "--json", "record", "bogus_node", "m", "2026-11-06", "1", "pct", "t")
    assert e.value.code == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1
    rep = json.loads(out[0])
    assert rep["cmd"] == "record" and "pass --graph-file" in rep["error"]


def test_record_then_series_round_trips_as_json(capsys, tmp_path):
    rec = run_json(capsys, tmp_path, "record", "fed_funds_rate", "upper", "2026-11-05", "4.5", "pct", "test")
    assert rec["rows"] == 1 and rec["graph_file"] == gm.US_MACRO
    s = run_json(capsys, tmp_path, "series", "fed_funds_rate")
    assert [(p["as_of"], p["value"]) for p in s["points"]] == [("2026-11-05", 4.5)]
    assert s["stored_elsewhere"] == []


def test_empty_series_json_still_says_where_the_node_is_stored(capsys, tmp_path):
    run_json(capsys, tmp_path, "record", "fed_funds_rate", "upper", "2026-11-05", "4.5", "pct", "test")
    s = run_json(capsys, tmp_path, "series", "fed_funds_rate", "--graph-file", gm.FED_HIKE)
    assert s["points"] == []
    assert s["stored_elsewhere"] == [{"graph_file": gm.US_MACRO, "metric": "upper", "n": 1,
                                      "latest": "2026-11-05"}]


def test_freshness_json_reports_expected_session_and_stale_count(capsys, tmp_path):
    run_json(capsys, tmp_path, "record", "fed_funds_rate", "upper", "2000-01-03", "4.5", "pct", "test")
    f = run_json(capsys, tmp_path, "freshness", "--stale-only")
    assert f["stale_count"] == 1 and f["entries"][0]["node_id"] == "fed_funds_rate"
    assert f["expected"] == f["entries"][0]["expected"]


def test_latest_on_an_empty_graph(capsys, tmp_path):
    assert run_json(capsys, tmp_path, "latest") == {
        "cmd": "latest", "graph_file": gm.INDIA_OPEN, "as_of": None, "nodes": {}}
    assert run(capsys, tmp_path, "latest").strip() == "{}"


def test_graph_file_takes_a_bare_name_and_rejects_an_unknown_graph(tmp_path, capsys):
    name = gm.INDIA_OPEN.split("/")[1]
    assert run_json(capsys, tmp_path, "latest", "--graph-file", name)["graph_file"] == gm.INDIA_OPEN
    with pytest.raises(SystemExit):
        gm.main(["--db", str(tmp_path / "m.db"), "--json", "freshness", "--graph-file", "nope.json"])
    assert "no graph file" in json.loads(capsys.readouterr().out)["error"]
