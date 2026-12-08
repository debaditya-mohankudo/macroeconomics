import copy
import glob
import json
import os
from datetime import date, datetime

import pytest

from stock_tracker.utils.run_walker import (
    evaluate_gates,
    gate_polarities,
    load_graph,
    plan_run,
    resolve_trading_date,
    step_order,
)

CFG = {
    "exchange": "NSE", "yf_ticker": "X.NS", "fno": True,
    "nse_url": "https://www.nseindia.in/get-quotes/equity?symbol=X",
    "sector": {"name": "s"}, "thesis_mode": "accumulation_watch",
}
MON = datetime(2026, 9, 21, 16, 30)  # Monday, after NSE close
SUN = datetime(2026, 9, 20, 16, 30)


def _plan(cfg=CFG, state=None, now=MON, done=()):
    graph = load_graph()
    return {r["id"]: r for r in plan_run(graph, evaluate_gates(cfg, state or {}, now), set(done))}


def test_step_order_follows_process_graph():
    order = step_order(load_graph())
    assert order[:3] == ["step_0", "step_1", "step_2"]
    assert order.index("step_4b") < order.index("step_4a")  # graph order, not numeric
    assert order[-1] == "step_7"


def test_weekend_run_is_not_skipped():
    # A run is keyed to the trading date, not the day it is run: a Sunday run is
    # a legitimate run for Friday's session, so the weekend gate only annotates.
    plan = _plan(now=SUN)
    assert plan["step_0"]["state"] == plan["step_2"]["state"] == "pending"
    assert not any("gate_weekend_holiday" in r.get("reason", "") for r in plan.values())
    assert any("gate_weekend_holiday" in n for n in plan["step_0"]["notes"])


def test_weekend_run_after_fridays_checkpoint_is_already_covered():
    plan = _plan(state={"prior_checkpoint": {"date": "2026-09-18"}}, now=SUN)
    assert plan["step_0"]["state"] == plan["step_1"]["state"] == "pending"
    assert all(plan[s]["state"] == "skipped" for s in ("step_2", "step_4", "step_7"))


def test_weekend_resolves_to_the_prior_friday():
    assert resolve_trading_date(SUN, "NSE") == (
        date(2026, 9, 18),
        "run is keyed to the trading date, not the day it is run: 2026-09-20 resolves to the NSE session of 2026-09-18",
    )


def test_weekday_holiday_resolves_to_the_previous_session():
    # NSE closed Fri 2026-10-02 (Gandhi Jayanti); the session is Thu 2026-10-01.
    trading_date, note = resolve_trading_date(datetime(2026, 10, 2, 16, 30), "NSE")
    assert trading_date == date(2026, 10, 1) and note
    assert _plan(now=datetime(2026, 10, 2, 16, 30))["step_2"]["state"] == "pending"


def test_ordinary_trading_day_has_no_note():
    assert resolve_trading_date(MON, "NSE") == (date(2026, 9, 21), None)


def test_already_covered_skips_step_2_onward_but_not_0_1():
    plan = _plan(state={"prior_checkpoint": {"date": "2026-09-21"}})
    assert plan["step_0"]["state"] == plan["step_1"]["state"] == "pending"
    assert all(plan[s]["state"] == "skipped" for s in ("step_2", "step_4", "step_7"))


def test_same_call_group_marks_update_run_steps_done():
    plan = _plan(done=["step_2"])
    for s in ("step_4", "step_4a", "step_4c", "step_4d"):
        assert plan[s]["state"] == "done"


def test_config_gates():
    no_fno = _plan(cfg={**CFG, "fno": None, "sector": None})
    assert no_fno["step_2c"]["state"] == "skipped"
    assert no_fno["step_3b"]["state"] == "skipped"
    assert no_fno["step_3c"]["state"] == "skipped"
    assert _plan()["step_2c"]["state"] == "pending"


def test_us_listing_skips_nse_only_steps():
    plan = _plan(cfg={**CFG, "exchange": "NYSE", "fno": None})
    assert plan["step_2b"]["state"] == "skipped"


def test_quarter_gates_are_unresolved_not_guessed():
    plan = _plan(state={"prior_forecast": {"date": "2026-09-20"}})
    assert plan["step_5"]["state"] == "unresolved"
    assert plan["step_5b"]["state"] == "unresolved"  # quarterly None, forecast fresh


def test_step_5b_runs_when_forecast_stale():
    plan = _plan(state={"prior_forecast": {"date": "2026-08-01"}})
    assert plan["step_5b"]["state"] == "pending"  # ANY gate holding is enough


def test_step_4b_needs_distribution_and_trigger():
    dist = {**CFG, "thesis_mode": "distribution_watch"}
    assert _plan(cfg=dist)["step_4b"]["state"] == "skipped"
    assert _plan(cfg={**dist, "accumulation_trigger": {"x": 1}})["step_4b"]["state"] == "pending"


def test_us_listing_plans_short_volume_and_skips_shareholding():
    plan = _plan(cfg={**CFG, "exchange": "NYSE", "fno": None})
    assert plan["step_2b_us"]["state"] == "pending"
    assert plan["step_2b"]["state"] == "skipped"
    assert plan["step_5"]["state"] == "skipped"
    assert "gate_has_disclosed_shareholding" in plan["step_5"]["reason"]
    assert _plan(done=["step_2"], cfg={**CFG, "exchange": "NYSE"})["step_2b_us"]["state"] == "done"


def test_nse_listing_skips_short_volume_and_keeps_shareholding_open():
    plan = _plan()
    assert plan["step_2b_us"]["state"] == "skipped"
    assert plan["step_5"]["state"] == "unresolved"  # quarter staleness, not the US gate


def test_shareholding_is_gated_on_exchange_not_on_a_null_bse_code():
    plan = _plan(cfg={**CFG, "bse_scrip_code": None})
    assert plan["step_5"]["state"] == "unresolved"


def test_every_real_config_plans_against_the_graph():
    graph = load_graph()
    for path in glob.glob(os.path.join(os.path.dirname(__file__), "..", "stock_tracker", "configs", "*.json")):
        cfg = json.load(open(path))
        plan = plan_run(graph, evaluate_gates(cfg, {}, MON), set())
        assert {r["id"] for r in plan} == set(step_order(graph)), path
        us = cfg.get("exchange") in ("NYSE", "NASDAQ")
        assert (plan[[r["id"] for r in plan].index("step_5")]["state"] == "skipped") == us, path


def test_polarities_come_from_the_graph():
    pols = gate_polarities(load_graph())
    assert pols["gate_already_covered"] == "blocking"
    assert pols["gate_weekend_holiday"] == pols["gate_market_closed"] == "annotation"
    assert pols["gate_fno_eligible"] == "enabling"


def test_gate_missing_its_polarity_raises_instead_of_defaulting():
    graph = copy.deepcopy(load_graph())
    del graph["nodes"]["gate_has_sector"]["polarity"]
    with pytest.raises(ValueError, match="gate_has_sector"):
        gate_polarities(graph)
    with pytest.raises(ValueError, match="gate_has_sector"):
        plan_run(graph, evaluate_gates(CFG, {}, MON), set())


def test_graph_gate_with_no_evaluation_raises():
    graph = copy.deepcopy(load_graph())
    graph["nodes"]["gate_new"] = {"type": "gate", "polarity": "enabling", "label": "x", "condition": "x"}
    with pytest.raises(ValueError, match="gate_new"):
        plan_run(graph, evaluate_gates(CFG, {}, MON), set())


# --- stock-tracker-domain.json: vocabulary the walker surfaces, and its consistency ---

from stock_tracker.utils.run_walker import DOMAIN_GRAPH, REPO_ROOT, load_domain, term_context  # noqa: E402


def test_term_context_returns_definition_and_relations():
    out = term_context(load_domain(), ["SectorDemandDriver", "NoSuchTerm"])
    assert [t["term"] for t in out] == ["SectorDemandDriver"]
    assert out[0]["definition"]
    assert any(r["predicate"] == "calibrates" and r["object"] == "Catalyst" for r in out[0]["relations"])


def test_term_context_degrades_without_a_domain_graph():
    assert term_context(None, ["Catalyst"]) == []
    assert load_domain("/nonexistent/domain.json") is None


def test_next_step_attaches_terms_for_the_next_step(tmp_path, monkeypatch):
    from stock_tracker.utils import run_walker
    cfg = dict(CFG, slug="x", db_path=str(tmp_path / "x.db"))
    monkeypatch.setattr(run_walker, "load_config", lambda slug: cfg)
    r = run_walker.next_step("x", done=["step_0", "step_1", "step_2", "step_2b", "step_2c", "step_3"], now=MON)
    assert r["next"]["id"] == "step_3a"
    assert {t["term"] for t in r["next"]["terms"]} == {"SectorDemandDriver", "Catalyst"}


def test_next_step_survives_a_broken_domain_graph(tmp_path, monkeypatch):
    from stock_tracker.utils import run_walker
    cfg = dict(CFG, slug="x", db_path=str(tmp_path / "x.db"))
    monkeypatch.setattr(run_walker, "load_config", lambda slug: cfg)
    monkeypatch.setattr(run_walker, "DOMAIN_GRAPH", "/nonexistent/domain.json")
    monkeypatch.setattr(run_walker, "load_domain", lambda path=None: None)
    r = run_walker.next_step("x", done=["step_0", "step_1", "step_2", "step_2b", "step_2c", "step_3"], now=MON)
    assert r["next"]["id"] == "step_3a" and "terms" not in r["next"]


def test_domain_relations_resolve_to_defined_terms_and_predicates():
    d = load_domain()
    terms, preds = set(d["terms"]), set(d["meta"]["predicates"])
    bad = [r for r in d["relations"]
           if r["subject"] not in terms or r["object"] not in terms or r["predicate"] not in preds]
    assert not bad, bad


def test_process_graph_refers_to_defined_terms():
    terms = set(load_domain()["terms"])
    missing = {t for n in load_graph()["nodes"].values() for t in n.get("refers_to_term", [])} - terms
    assert not missing, missing


def test_domain_evidence_pointers_resolve():
    """evidence is 'repo/relative/file:symbol'; the file must exist and contain the symbol."""
    unresolved = []
    for name, term in load_domain()["terms"].items():
        path, _, symbol = term["evidence"].partition(":")
        full = os.path.join(REPO_ROOT, path)
        if not os.path.isfile(full):
            unresolved.append((name, term["evidence"], "no such file"))
        elif symbol and symbol.lower() not in open(full).read().lower():
            unresolved.append((name, term["evidence"], "symbol not in file"))
    assert not unresolved, unresolved
