"""Terminal view of the Market Signals tiles.

    uv run python -m stock_tracker.market_tui

Reads each tile's latest watch_next row and works out its age when shown, again
every REFRESH_SECONDS and on `r`, so a screen left open does not keep saying
Fresh. Viewing fetches no market data and writes nothing.

`s` on a tile, confirmed with `y`, hands the terminal to Claude Code running
that tile's skill. That run does fetch and write; the TUI reloads when it exits.

watch_next text is free-form, so every widget that shows it has markup off:
a stray `[...]` would otherwise raise MarkupError and kill the app.
"""
import subprocess
from collections.abc import Callable
from datetime import date
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Header, Static

from stock_tracker.utils.market_tiles import NO_DATA, SPEC, STALE, Tile, load_spec, load_tile, tile_data

REFRESH_SECONDS = 60
COLUMNS = 2
REPO_ROOT = Path(__file__).resolve().parents[1]  # the run skills are project skills


def run_claude(skill: str) -> int:
    """Interactive Claude Code on `skill`, in this terminal. Returns its exit code."""
    return subprocess.run(["claude", skill], cwd=REPO_ROOT).returncode


def pill(tile: Tile) -> str:
    if tile.state == NO_DATA:
        return NO_DATA
    # Only `as_of` dates the data; `updated` and `session` date the run.
    source = "as of" if tile.date_field == "as_of" else "run"
    return f"{tile.state} {tile.age}d · {source} {tile.date[5:]}"


def signal(tile: Tile) -> dict:
    """The row's `tile` object, or {} when it is absent or not an object."""
    return tile_data(tile.body)[0]


def problem(tile: Tile) -> str | None:
    if tile.error:
        return f"Read failed: {tile.error}"
    if not signal(tile):
        return "No `tile` object in watch_next yet."
    return None


def signal_lines(tile: Tile) -> list[str]:
    v = signal(tile)
    return [str(v[k]) for k in ("label", "big", "chg") if v.get(k) not in (None, "")]


def card_text(tile: Tile) -> str:
    lines = [tile.spec["label"], pill(tile)]
    if note := problem(tile):
        lines.append(note)
        if tile.body:
            lines.append(tile.headline)
    else:
        lines += signal_lines(tile)
    return "\n".join(lines)


def _stat_lines(stats: list) -> list[str]:
    return [f"  {a}: {b}" if b != "" else f"  {a}" for a, b in stats]


def detail_text(tile: Tile) -> str:
    v = signal(tile)
    blocks = [f"{tile.spec['label']}\n{pill(tile)}"]
    if note := problem(tile):
        blocks.append(note)
    if lines := signal_lines(tile):
        blocks.append("\n".join(lines))
    if tile.headline != "—":
        blocks.append(f"Read: {tile.headline}")
    if v.get("stats"):
        blocks.append("\n".join(["Stats", *_stat_lines(v["stats"])]))
    extra = tile.spec.get("extra")
    if extra and (tile.body or {}).get(extra["field"]):
        blocks.append(f"{extra['label']}: {tile.body[extra['field']]}")
    for key, title in (("watch", "Watch"), ("meta", "Meta")):
        if v.get(key):
            blocks.append(f"{title}: {v[key]}")
    blocks.append(f"Refresh with: {tile.spec['skill']}")
    return "\n\n".join(blocks)


class TileCard(Static, can_focus=True):
    BINDINGS = [Binding("enter", "app.open_tile", "Details"), Binding("s", "app.run_skill", "Run skill")]

    def __init__(self, tile_id: str) -> None:
        super().__init__("", id=f"t-{tile_id}", markup=False)
        self.tile: Tile | None = None

    def show(self, tile: Tile) -> None:
        self.tile = tile
        self.set_class(tile.state == STALE, "stale")
        self.set_class(tile.state == NO_DATA, "nodata")
        self.update(card_text(tile))


class DetailScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "Back"), Binding("s", "app.run_skill", "Run skill")]

    def __init__(self, card: TileCard) -> None:
        super().__init__()
        self.card = card  # reload updates the card in place, so this stays current

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll():
            yield Static("", id="detail", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.show()
        self.query_one(VerticalScroll).focus()

    def show(self) -> None:
        self.query_one("#detail", Static).update(detail_text(self.card.tile))


class ConfirmRun(ModalScreen[bool]):
    """A run costs money and writes data, so only `y` starts it."""

    BINDINGS = [Binding("y", "dismiss(True)", "Run"), Binding("n,escape", "dismiss(False)", "Cancel")]

    def __init__(self, skill: str) -> None:
        super().__init__()
        self.skill = skill

    def compose(self) -> ComposeResult:
        yield Static(f"Run {self.skill} in Claude Code?\n\ny = run    n = cancel", id="confirm", markup=False)


class MarketApp(App):
    TITLE = "Market Signals"
    CSS = """
    Grid { grid-rows: 7; height: auto; }
    TileCard { height: 100%; border: round $success; padding: 0 1; }
    TileCard.stale { border: round $warning; }
    TileCard.nodata { border: round $error; }
    TileCard:focus { border: double $accent; background: $boost; }
    #detail { padding: 1 2; }
    ConfirmRun { align: center middle; }
    #confirm { width: auto; border: round $accent; background: $surface; padding: 1 3; }
    """
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "reload", "Reload"),
        Binding("left", "move(-1)", "Move", show=False),
        Binding("right", "move(1)", "Move", show=False),
        Binding("up", f"move(-{COLUMNS})", "Move", show=False),
        Binding("down", f"move({COLUMNS})", "Move", show=False),
    ]

    def __init__(self, spec_path: Path = SPEC, today: Callable[[], date] = date.today,
                 read: Callable[[str], dict] | None = None,
                 run: Callable[[str], int] = run_claude) -> None:
        super().__init__()
        self.specs = load_spec(spec_path)["tiles"]
        self.today = today
        self.read = read
        self.run_skill = run

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(can_focus=False):
            with Grid():
                for spec in self.specs:
                    yield TileCard(spec["id"])
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(Grid).styles.grid_size_columns = COLUMNS
        self.action_reload()
        self.query_one(TileCard).focus()
        self.set_interval(REFRESH_SECONDS, self.action_reload)

    def action_reload(self) -> None:
        today = self.today()
        home = self.screen_stack[0]
        for spec in self.specs:
            home.query_one(f"#t-{spec['id']}", TileCard).show(load_tile(spec, today, self.read))
        self.sub_title = today.isoformat()
        if isinstance(self.screen, DetailScreen):
            self.screen.show()

    def action_open_tile(self) -> None:
        if isinstance(self.focused, TileCard):
            self.push_screen(DetailScreen(self.focused))

    def action_run_skill(self) -> None:
        if isinstance(self.screen, DetailScreen):
            card = self.screen.card
        elif isinstance(self.focused, TileCard):
            card = self.focused
        else:
            return
        skill = card.tile.spec["skill"]
        self.push_screen(ConfirmRun(skill), lambda yes: self.launch(skill) if yes else None)

    def launch(self, skill: str) -> None:
        try:
            with self.suspend():
                code = self.run_skill(skill)
        except Exception as exc:  # no claude on PATH, or a terminal that cannot suspend
            self.notify(f"Could not run {skill}: {exc}", severity="error", markup=False)
        else:
            if code:
                self.notify(f"{skill}: claude exited with {code}", severity="warning", markup=False)
        self.action_reload()

    def action_move(self, step: int) -> None:
        cards = list(self.screen.query(TileCard))
        if self.focused in cards:
            target = cards.index(self.focused) + step
            if 0 <= target < len(cards):
                # set_focus is immediate; Widget.focus() is deferred, so keys
                # typed in a burst would all act on the old card.
                self.screen.set_focus(cards[target])
                cards[target].scroll_visible()


if __name__ == "__main__":
    MarketApp().run()
