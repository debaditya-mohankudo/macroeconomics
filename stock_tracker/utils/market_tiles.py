"""Market Signals tiles: loading and staleness, shared by the fill script, the TUI and the Mac app.

    uv run python -m stock_tracker.utils.market_tiles   # JSON for ~/workspace/mac_app/market_signals

Contract
  * Every tile in tiles.json comes back, in order. A read that fails leaves
    `body` None and says why in `error`; it never raises.
  * The date is the first YYYY-MM-DD in `as_of`, else `updated`, else `session`.
    `date_field` names which one, because only `as_of` is a data date.
  * State is Fresh (age <= stale_days), Stale (older) or No data. A date that is
    missing, not a real calendar date, or after `today` is No data, never Fresh.
  * Renderers take the `tile` object only from `tile_data`, which never raises
    and names what it had to drop or reshape.
  * Nothing is cached: age is whatever `today` makes it at the time of the call.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from stock_tracker.utils import watch_next_store as wn

SPEC = Path(__file__).resolve().parents[2] / "dashboards/market-signals/templates/tiles.json"
STALE_DAYS = 3  # default when a tile sets no stale_days
HEAD_MAX = 110
FRESH, STALE, NO_DATA = "Fresh", "Stale", "No data"
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Tile:
    spec: dict
    body: dict | None
    headline: str
    date: str | None  # None whenever state is No data
    date_field: str | None
    state: str
    age: int | None
    error: str | None


def load_spec(path: Path = SPEC) -> dict:
    return json.loads(path.read_text())


def headline(body: dict) -> str:
    r = body.get("regime")
    if isinstance(r, dict):
        r = r.get("lean")
    if not isinstance(r, str) or not r.strip():
        return "—"
    r = re.sub(r"^\[[^\]]*\]\s*", "", r.strip())
    first = re.split(r"(?<=[a-z0-9)%])\.\s|;\s", r.strip(), maxsplit=1)[0]
    if len(first) > HEAD_MAX:
        first = first[:HEAD_MAX].rsplit(" ", 1)[0] + "…"
    return first


def tile_data(body: dict | None) -> tuple[dict, list[str]]:
    """The row's `tile` object made safe to render, and what was wrong with it.

    Well-formed values pass through unchanged. A non-object tile becomes {}, a
    stat that is not a [label, value] pair becomes [its text, ""], a bar that is
    not a number is dropped and a non-text meta is turned into text.
    """
    raw = (body or {}).get("tile")
    if not raw:
        return {}, []
    if not isinstance(raw, dict):
        return {}, ["`tile` is not an object"]
    v, problems = dict(raw), []
    if stats := v.get("stats"):
        rows = stats if isinstance(stats, list) else [stats]
        pairs = [list(s) if isinstance(s, (list, tuple)) and len(s) == 2 else [str(s), ""] for s in rows]
        if not isinstance(stats, list) or any(not isinstance(s, (list, tuple)) or len(s) != 2 for s in rows):
            problems.append("`stats` is not a list of [label, value] pairs")
        v["stats"] = pairs
    if v.get("bar") is not None:
        try:
            int(v["bar"])
        except (TypeError, ValueError, OverflowError):
            del v["bar"]
            problems.append("`bar` is not a number")
    if v.get("meta"):
        v["meta"] = str(v["meta"])
    return v, problems


def dated(body: dict) -> tuple[str | None, str | None]:
    """(date, field it came from)."""
    for k in ("as_of", "updated", "session"):
        m = _DATE.search(str(body.get(k) or ""))
        if m:
            return m.group(0), k
    return None, None


def staleness(day: str | None, stale_days: int, today: date) -> tuple[str, int | None]:
    try:
        age = (today - date.fromisoformat(day or "")).days
    except ValueError:
        return NO_DATA, None
    if age < 0:
        return NO_DATA, None
    return (FRESH if age <= stale_days else STALE), age


def date_pill(day: str, state: str, age: int | None) -> str:
    """The published pill, e.g. `11-26 · Stale 3d`."""
    if state == NO_DATA:
        return NO_DATA
    return f"{day[5:]} · " + (f"{STALE} {age}d" if state == STALE else state)


def load_tile(spec: dict, today: date, read: Callable[[str], dict] | None = None) -> Tile:
    try:
        body = (read or wn.read)(Path(spec["graph"]).name)
        day, field = dated(body)
        head, error = headline(body), None
    except Exception as exc:
        body, day, field, head, error = None, None, None, "—", f"{type(exc).__name__}: {exc}"
    state, age = staleness(day, spec.get("stale_days", STALE_DAYS), today)
    if state == NO_DATA:
        day = field = None
    return Tile(spec, body, head, day, field, state, age, error)


def view(tile: Tile) -> dict:
    """One tile as the plain strings the Mac app shows. Absent values are ""."""
    v = tile_data(tile.body)[0]

    def text(key: str) -> str:
        return "" if v.get(key) is None else str(v[key])

    if tile.state == NO_DATA:
        pill = NO_DATA
    else:  # only `as_of` dates the data; `updated` and `session` date the run
        source = "as of" if tile.date_field == "as_of" else "run"
        pill = f"{tile.state} {tile.age}d · {source} {tile.date[5:]}"
    problem = f"Read failed: {tile.error}" if tile.error else ("" if v else "No `tile` object in watch_next yet.")
    extra = tile.spec.get("extra") or {}
    more = (tile.body or {}).get(extra.get("field"))
    return {
        "id": tile.spec["id"], "label": tile.spec["label"], "skill": tile.spec["skill"],
        "state": tile.state, "pill": pill, "problem": problem,
        "dir": text("dir"), "arrow": text("arrow"), "signal": text("label"), "big": text("big"),
        "chg": text("chg"), "watch": text("watch"), "meta": text("meta"),
        "headline": "" if tile.headline == "—" else tile.headline,
        "stats": [[str(a), str(b)] for a, b in v.get("stats") or []],
        "extra": f"{extra['label']}: {more}" if more else "",
    }


def export(today: date, read: Callable[[str], dict] | None = None, path: Path = SPEC) -> dict:
    return {"tiles": [view(load_tile(s, today, read)) for s in load_spec(path)["tiles"]]}


if __name__ == "__main__":
    print(json.dumps(export(date.today())))
