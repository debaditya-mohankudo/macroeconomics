"""Standalone terminal app for iterative S/R chart analysis (task:43608c31).

Retype a ticker, rerun, compare -- without round-tripping through Claude/MCP
for every new symbol. Calls stock_tracker.utils.chart_tools directly.
"""

from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import DataTable, Footer, Header, Input, Static
from textual_plotext import PlotextPlot

from stock_tracker.utils.chart_tools import analyze_sr_chart, draw_sr_chart


class ChartApp(App):
    CSS = """
    Input { dock: top; }
    PlotextPlot { height: 2fr; }
    DataTable { height: 1fr; }
    #status { height: auto; padding: 0 1; }
    """

    BINDINGS = [("ctrl+c", "quit", "Quit")]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Input(placeholder="Enter ticker (e.g. ^CNXIT, RELIANCE.NS) and press Enter")
        with Vertical():
            yield Static("", id="status")
            yield PlotextPlot()
            yield DataTable(id="levels")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#levels", DataTable)
        table.add_columns("Level", "Role", "Touches")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        ticker = event.value.strip()
        if not ticker:
            return
        self.run_chart(ticker)

    def run_chart(self, ticker: str) -> None:
        status = self.query_one("#status", Static)
        status.update(f"Fetching {ticker}...")
        try:
            result = analyze_sr_chart(ticker)
        except Exception as exc:
            status.update(f"[red]Error loading {ticker}: {exc}[/red]")
            return

        plot_widget = self.query_one(PlotextPlot)
        size = (max(plot_widget.size.width, 40), max(plot_widget.size.height, 15))
        draw_sr_chart(plot_widget.plt, result["df"], result["levels"], ticker, size=size)
        plot_widget.refresh()

        table = self.query_one("#levels", DataTable)
        table.clear()
        for lvl in result["levels"]:
            band = (
                f"{lvl['band_low']:,.0f}-{lvl['band_high']:,.0f}"
                if lvl["band_low"] != lvl["band_high"]
                else f"{lvl['price']:,.0f}"
            )
            table.add_row(band, lvl["role"].capitalize(), str(lvl["touch_count"]))

        status.update(
            f"{ticker} @ {result['current_price']:,.2f} -- phase: {result['phase']} "
            f"(analyzed {result['analyzed_at']})"
        )


def main() -> None:
    ChartApp().run()


if __name__ == "__main__":
    main()
