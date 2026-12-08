import asyncio
import contextlib
import json
from datetime import date

import pytest

from scripts import fill_market_datasheet, fill_market_tiles
from stock_tracker import market_tui as tui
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


@pytest.mark.parametrize("body", [{}, {"as_of": "none"}, {"as_of": "2027-01-01"}, {"tile": "text"}])
def test_published_pill_is_never_fresh_without_a_usable_date(body):
    page = fill_market_tiles.artifact_tile(mt.load_tile(SPECS[0], TODAY, lambda _: {**body, "tile": {}}))
    assert "No data" in page and "Fresh" not in page


def test_non_object_tile_and_malformed_stats_render_as_text():
    text = tui.detail_text(mt.load_tile(SPECS[0], TODAY, lambda _: {"tile": ["a"]}))
    assert "No `tile` object" in text
    junk = tui.detail_text(mt.load_tile(SPECS[3], TODAY, read))
    assert "['only-one']" in junk and "7" in junk


def test_screen_shows_every_tile_opens_detail_and_ages_on_reload(tmp_path):
    spec = tmp_path / "tiles.json"
    spec.write_text(json.dumps({"tiles": SPECS}))
    now = [TODAY]

    async def run():
        app = tui.MarketApp(spec, today=lambda: now[0], read=read)
        async with app.run_test(size=(80, 24)) as pilot:
            shown = {c.id: str(c.render()) for c in app.query(tui.TileCard)}
            assert list(shown) == ["t-good", "t-gone", "t-bare", "t-junk"]
            assert "Fresh 1d · as of 11-25" in shown["t-good"] and "UP [/x]" in shown["t-good"]
            assert "Read failed" in shown["t-gone"] and "No data" in shown["t-gone"]
            assert "Stale 6d · run 11-20" in shown["t-bare"]

            await pilot.press("enter")
            detail = str(app.screen.query_one("#detail").render())
            assert "HY [/y]: 3.72" in detail and "watch [/z]" in detail and "/good" in detail

            now[0] = date(2026, 11, 28)  # left open overnight: the detail must age too
            await pilot.press("r")
            assert "Stale 3d" in str(app.screen.query_one("#detail").render())

            await pilot.press("escape", "right", "down", "enter")
            assert "JUNK" in str(app.screen.query_one("#detail").render())

            # A burst of keys (seen in tmux): each must act on the card before it.
            await pilot.press("escape")
            app.screen.set_focus(app.query_one("#t-good"))
            app.action_move(1)
            app.action_move(1)
            assert app.focused.id == "t-bare"
            assert all(c.size.height >= 4 for c in app.query(tui.TileCard))

    asyncio.run(run())


@pytest.mark.parametrize("raw", [
    "text", ["a"], 5,
    {"stats": [["only-one"], 7, "ab", ["a", "b", "c"]]},
    {"stats": 3}, {"stats": {"k": "v"}},
    {"bar": "x"}, {"bar": [1]}, {"bar": float("inf")},
    {"meta": 5},
])
def test_malformed_tile_renders_everywhere_and_is_reported(raw, monkeypatch):
    body = {"as_of": "2026-11-26", "tile": raw}
    tile = mt.load_tile(SPECS[0], TODAY, lambda _: body)
    monkeypatch.setattr(fill_market_datasheet.wn, "read", lambda _: body)
    fill_market_tiles.artifact_tile(tile)
    fill_market_datasheet.summary(SPECS[0])
    json.dumps(mt.view(tile))
    tui.detail_text(tile)
    tui.card_text(tile)
    if raw != {"meta": 5}:  # coerced silently: nothing is lost
        assert mt.tile_data(body)[1]


def test_well_formed_tile_passes_through_unchanged():
    raw = {"bar": "42", "stats": [["a", 1]], "meta": "m", "dir": "up"}
    assert mt.tile_data({"tile": raw}) == (raw, [])


@pytest.mark.parametrize("body, warned", [
    ({"as_of": "2026-11-25"}, False),
    ({"as_of": "11-25 settled", "updated": "2026-11-26"}, True),
    ({"session": "2026-11-26 pass 1"}, True),
    ({}, False),
])
def test_publishing_warns_when_the_date_is_the_run_date(body, warned):
    got = fill_market_tiles.warnings(mt.load_tile(SPECS[0], TODAY, lambda _: body))
    assert any("not the data" in w for w in got) is warned


@pytest.mark.parametrize("keys, ran", [
    (("s", "y"), ["/good"]),
    (("s", "n"), []),
    (("s", "escape"), []),
    (("s", "enter"), []),
    (("enter", "s", "y"), ["/good"]),
])
def test_only_y_starts_the_tile_skill(keys, ran, tmp_path, monkeypatch):
    spec = tmp_path / "tiles.json"
    spec.write_text(json.dumps({"tiles": SPECS}))
    called = []
    monkeypatch.setattr(tui.MarketApp, "suspend", lambda self: contextlib.nullcontext())

    async def go():
        app = tui.MarketApp(spec, lambda: TODAY, read, run=lambda s: called.append(s) or 0)
        async with app.run_test() as pilot:
            await pilot.press(*keys)
            await pilot.pause()

    asyncio.run(go())
    assert called == ran


@pytest.mark.parametrize("run, message", [
    (lambda s: (_ for _ in ()).throw(FileNotFoundError("claude")), "Could not run /good"),
    (lambda s: 2, "exited with 2"),
])
def test_a_failed_launch_is_shown_not_raised(run, message, tmp_path, monkeypatch):
    spec = tmp_path / "tiles.json"
    spec.write_text(json.dumps({"tiles": SPECS}))
    monkeypatch.setattr(tui.MarketApp, "suspend", lambda self: contextlib.nullcontext())

    async def go():
        app = tui.MarketApp(spec, lambda: TODAY, read, run=run)
        async with app.run_test() as pilot:
            await pilot.press("s", "y")
            await pilot.pause()
            assert any(message in n.message for n in app._notifications)

    asyncio.run(go())


def test_export_returns_every_tile_with_its_state(tmp_path):
    spec = tmp_path / "tiles.json"
    spec.write_text(json.dumps({"tiles": SPECS}))
    good, gone, bare, _ = mt.export(TODAY, read, spec)["tiles"]
    assert (good["pill"], good["big"], good["problem"]) == ("Fresh 1d · as of 11-25", "92%", "")
    assert gone["state"] == mt.NO_DATA and gone["problem"].startswith("Read failed")
    assert bare["pill"] == "Stale 6d · run 11-20" and bare["headline"] == "Calm"
