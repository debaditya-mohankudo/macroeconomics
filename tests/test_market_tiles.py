import json
from datetime import date

import pytest

from stock_tracker.utils import market_tiles as mt
from stock_tracker.utils.watch_next_store import NoRowError

TODAY = date(2026, 11, 26)
SPECS = [{"id": i, "label": i.upper(), "graph": f"ontology/{i}.json", "skill": f"/{i}", "stale_days": 1}
         for i in ("good", "gone", "bare", "junk")]
BODIES = {
    "good.json": {"as_of": "2026-11-25", "tile": {"label": "UP [/x]", "big": "92%", "stats": [["HY [/y]", "3.72"]],
                                                  "watch": "watch [/z]", "meta": "m"}},
    "bare.json": {"updated": "2026-11-20", "regime": "Calm. More."},
    "junk.json": {"session": "2026-13-45", "tile": {"label": 5, "stats": [["only-one"], 7, "ab"], "bar": "x"}},
}


def read(name):
    if name not in BODIES:
        raise NoRowError(f"no row for {name}")
    return BODIES[name]


@pytest.mark.parametrize("day, state, age", [
    ("2026-11-26", mt.FRESH, 0),
    ("2026-11-23", mt.FRESH, 3),
    ("2026-11-22", mt.STALE, 4),
    ("2026-11-27", mt.NO_DATA, None),
    ("2026-13-45", mt.NO_DATA, None),
    (None, mt.NO_DATA, None),
])
def test_staleness_boundaries(day, state, age):
    assert mt.staleness(day, 3, TODAY) == (state, age)


def test_load_names_the_date_field_and_never_raises():
    good, gone, bare, junk = (mt.load_tile(s, TODAY, read) for s in SPECS)
    assert (good.date, good.date_field, good.state) == ("2026-11-25", "as_of", mt.FRESH)
    assert (bare.date_field, bare.state, bare.age) == ("updated", mt.STALE, 6)
    assert gone.body is None and gone.state == mt.NO_DATA and "NoRowError" in gone.error
    assert (junk.date, junk.state) == (None, mt.NO_DATA)


@pytest.mark.parametrize("body", [{}, {"as_of": "none"}, {"as_of": "2027-01-01"}])
def test_pill_is_never_fresh_without_a_usable_date(body):
    assert mt.view(mt.load_tile(SPECS[0], TODAY, lambda _: body))["pill"] == mt.NO_DATA


@pytest.mark.parametrize("raw", [
    "text", ["a"], 5,
    {"stats": [["only-one"], 7, "ab", ["a", "b", "c"]]},
    {"stats": 3}, {"stats": {"k": "v"}},
    {"bar": "x"}, {"bar": [1]}, {"bar": float("inf")},
    {"meta": 5},
])
def test_malformed_tile_exports_and_is_reported(raw):
    body = {"as_of": "2026-11-26", "tile": raw}
    json.dumps(mt.view(mt.load_tile(SPECS[0], TODAY, lambda _: body)))
    if raw != {"meta": 5}:  # coerced silently: nothing is lost
        assert mt.tile_data(body)[1]


def test_well_formed_tile_passes_through_unchanged():
    raw = {"bar": "42", "stats": [["a", 1]], "meta": "m", "dir": "up"}
    assert mt.tile_data({"tile": raw}) == (raw, [])


def test_export_returns_every_tile_with_its_state(tmp_path):
    spec = tmp_path / "tiles.json"
    spec.write_text(json.dumps({"tiles": SPECS}))
    good, gone, bare, _ = mt.export(TODAY, read, spec)["tiles"]
    assert (good["pill"], good["big"], good["problem"]) == ("Fresh 1d · as of 11-25", "92%", "")
    assert gone["state"] == mt.NO_DATA and gone["problem"].startswith("Read failed")
    assert bare["pill"] == "Stale 6d · run 11-20" and bare["headline"] == "Calm"
