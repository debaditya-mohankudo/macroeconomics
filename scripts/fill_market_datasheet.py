"""Render the Market Signals datasheet: the graph_metrics rows behind each dashboard tile.

For every tile in dashboards/market-signals/templates/tiles.json, takes the latest reading per
(node_id, metric) from ~/project-companion/data/graph_metrics.db for that tile's graph, with the
previous reading and change, source and confidence. Only series updated within WINDOW_DAYS of the
graph's newest reading are shown (capped at MAX_ROWS), so retired series do not clutter the page.
The pill reuses the tile's `stale_days`. Positions and portfolio data are never read here.

Writes dashboards/market-signals/datasheet.html (gitignored) from templates/datasheet_page.tmpl.
Preview it locally, then publish that file as the companion artifact once approved:

    uv run python scripts/fill_market_datasheet.py
"""
import html
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from stock_tracker.utils.market_tiles import STALE, STALE_DAYS, date_pill, headline, load_spec, staleness, tile_data  # noqa: E402
from stock_tracker.utils import watch_next_store as wn  # noqa: E402

TPL = ROOT / "dashboards/market-signals/templates"
OUT = ROOT / "dashboards/market-signals/datasheet.html"
DB = Path.home() / "project-companion/data/graph_metrics.db"
WINDOW_DAYS = 14
MAX_ROWS = 60

SQL = """
select node_id, metric, as_of, value, value_text, unit, source, confidence, rn from (
  select *, row_number() over (partition by node_id, metric order by as_of desc, captured_at desc) as rn
  from node_metrics where graph_file = ?
) where rn <= 2 order by node_id, metric, rn
"""


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def fmt(v) -> str:
    if v is None:
        return ""
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:.4g}" if abs(v) < 1 else f"{v:,.2f}".rstrip("0").rstrip(".")


def readings(con: sqlite3.Connection, graph: str) -> list[dict]:
    """Latest reading per (node, metric), with the previous value attached as `prev`."""
    out: dict[tuple, dict] = {}
    for node, metric, as_of, value, text, unit, source, conf, rn in con.execute(SQL, (graph,)):
        if rn == 1:
            out[(node, metric)] = dict(node=node, metric=metric, as_of=as_of, value=value, text=text,
                                       unit=unit, source=source, conf=conf, prev=None)
        else:
            out[(node, metric)]["prev"] = value
    return list(out.values())


def summary(t: dict) -> str:
    """Per-tile read from the graph's watch_next: the tile object plus the one-line regime headline."""
    try:
        body = wn.read(Path(t["graph"]).name)
    except Exception:
        return ""
    v = tile_data(body)[0]
    out = ['<div class="sum">']
    if v:
        out.append(f'<p class="lead"><span class="dir {_e(v.get("dir", "flat"))}">{_e(v.get("arrow", ""))} {_e(v.get("label", ""))}</span>'
                   f' <strong>{_e(v.get("big", ""))}</strong> <span class="chg">{_e(v.get("chg", ""))}</span></p>')
    h = headline(body)
    if h != "—":
        out.append(f'<p class="read">{_e(h)}</p>')
    if v.get("stats"):
        out.append('<ul class="stats">' + "".join(f"<li><span>{_e(a)}</span><strong>{_e(b)}</strong></li>" for a, b in v["stats"]) + "</ul>")
    if v.get("watch"):
        out.append(f'<p class="watch">Watch: {_e(v["watch"])}</p>')
    out.append("</div>")
    return "".join(out) if len(out) > 2 else ""


def section(t: dict, con: sqlite3.Connection, today: date) -> str:
    graph = t["graph"]
    rows = readings(con, graph)
    head = f'<details id="d-{_e(t["id"])}"><summary><h2>{_e(t["label"])}</h2>'
    if not rows:
        return head + '<span class="pill none">No data</span><span class="g">' + _e(Path(graph).name) + '</span></summary>' + summary(t) + '<div class="empty">No rows in graph_metrics for this graph.</div></details>'
    newest = max(r["as_of"] for r in rows)
    cutoff = date.fromisoformat(newest).toordinal() - WINDOW_DAYS
    live = [r for r in rows if date.fromisoformat(r["as_of"]).toordinal() >= cutoff]
    live.sort(key=lambda r: (r["as_of"], r["node"], r["metric"]), reverse=True)
    shown = live[:MAX_ROWS]
    state, age = staleness(newest, t.get("stale_days", STALE_DAYS), today)
    pill = f'<span class="pill{" stale" if state == STALE else ""}">{_e(date_pill(newest, state, age))}</span>'
    body = []
    for r in shown:
        v = fmt(r["value"]) if r["value"] is not None else _e((r["text"] or "")[:60])
        chg, cls = "", ""
        if r["value"] is not None and r["prev"] is not None:
            d = r["value"] - r["prev"]
            chg, cls = (f"{d:+,.4g}", "up" if d > 0 else "dn" if d < 0 else "")
        old = ' class="old"' if r["as_of"] != newest else ""
        body.append(
            f"<tr{old}><td>{_e(r['node'])}</td><td>{_e(r['metric'])}</td><td class=\"n\" data-v=\"{_e(r['value'])}\">{v}</td>"
            f"<td>{_e(r['unit'])}</td><td class=\"n\">{_e(r['as_of'])}</td><td class=\"n {cls}\" data-v=\"{_e(chg)}\">{_e(chg)}</td>"
            f"<td class=\"m\">{_e(r['source'])}</td><td>{_e(r['conf'])}</td></tr>"
        )
    more = len(live) - len(shown)
    note = f'<p class="note">Latest reading per series from the last {WINDOW_DAYS} days{f"; {more} more not shown" if more > 0 else ""}. Change is vs the previous reading. Source: {_e(Path(graph).name)} in graph_metrics.db.</p>'
    return (head + pill + f'<span class="g">{_e(Path(graph).name)} · {len(shown)} series</span></summary>' + summary(t) +
            '<div class="tw"><table><thead><tr><th>Node</th><th>Metric</th><th>Value</th><th>Unit</th><th>As of</th><th>Change</th><th>Source</th><th>Conf.</th></tr></thead><tbody>'
            + "".join(body) + "</tbody></table></div>" + note + "</details>")


def main(today: date | None = None) -> None:
    today = today or date.today()
    spec = load_spec(TPL / "tiles.json")
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    secs = [section(t, con, today) for t in spec["tiles"]]
    page = (TPL / "datasheet_page.tmpl").read_text()
    sub = f"Readings behind each Market Signals tile, rebuilt from the metrics database on {today.isoformat()}."
    OUT.write_text(page.replace("{{sub}}", sub).replace("{{sections}}", "\n".join(secs)))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
