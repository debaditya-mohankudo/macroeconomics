"""The Parquet copy of node_metrics is re-exported after writes to the live store only."""
import json
import subprocess

import pytest

from stock_tracker.utils import bhavcopy_backfill as bb
from stock_tracker.utils import graph_metrics as gm

SET = ["set", "us_treasury_yields", "y10", "2026-10-02", "4.1", "pct", "test", "--new-metric"]


@pytest.fixture
def live(monkeypatch, tmp_path):
    """A temp file standing in for the live store, and the export commands run on it."""
    db, calls = tmp_path / "graph_metrics.db", []
    monkeypatch.setattr(gm, "DEFAULT_DB", db)
    monkeypatch.setattr(gm.shutil, "which", lambda _: "/x/mac")

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, run.code, "", "disk full" if run.code else "")
    run.code = 0
    monkeypatch.setattr(gm.subprocess, "run", run)
    return db, calls, run


def test_a_write_exports_once_and_a_read_does_not(live, capsys):
    db, calls, _ = live
    gm.main(["--db", str(db), *SET])
    assert calls == [["/x/mac", "sqlite", "export_parquet", str(db), "node_metrics"]]
    gm.main(["--db", str(db), "--json", "get", "us_treasury_yields"])
    gm.main(["--db", str(db), "freshness"])
    assert len(calls) == 1


def test_another_database_is_never_exported(live, tmp_path):
    _, calls, _ = live
    gm.main(["--db", str(tmp_path / "scratch.db"), *SET])
    assert calls == []


def test_a_failed_export_is_reported_and_the_row_is_kept(live, capsys):
    db, _, run = live
    run.code = 1
    gm.main(["--db", str(db), "--json", *SET])
    rep = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rep["rows"] == 1 and rep["parquet_error"] == "disk full"
    assert gm.init_db(db).execute("SELECT COUNT(*) FROM node_metrics").fetchone()[0] == 1


def test_a_missing_mac_cli_does_not_fail_the_load(live, monkeypatch, capsys):
    db, _, _ = live

    def gone(*a, **k):
        raise FileNotFoundError("mac")
    monkeypatch.setattr(gm.subprocess, "run", gone)
    gm.main(["--db", str(db), *SET])
    assert "Parquet copy not refreshed" in capsys.readouterr().err


def test_a_loader_that_fails_after_writing_still_exports(live, monkeypatch, capsys):
    db, calls, _ = live

    def partial(con, start):
        gm.record(con, gm.US_MACRO, "us_treasury_yields", "y10", "2026-10-02", 4.1, "pct", "test")
        raise RuntimeError("second leg")
    monkeypatch.setitem(gm.LOADERS, "load-fed", partial)
    with pytest.raises(SystemExit):
        gm.main(["--db", str(db), "--json", "load-fed"])
    assert len(calls) == 1


def test_a_backfill_exports_once_even_when_the_breaker_stops_it(live, monkeypatch):
    db, calls, _ = live

    def stopped(con, *a, **k):
        for day in ("2026-10-01", "2026-10-02"):
            gm.record(con, gm.US_MACRO, "us_treasury_yields", "y10", day, 4.1, "pct", "test")
        raise bb.CircuitBreakerTripped("5 in a row")
    monkeypatch.setattr(bb, "backfill", stopped)
    assert bb.main(["--db", str(db), "run", "--start", "2026-10-01", "--end", "2026-10-02"]) == 1
    assert len(calls) == 1
