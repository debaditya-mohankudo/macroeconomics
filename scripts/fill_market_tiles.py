"""Fill dashboards/market-signals/templates/index.html tiles from each graph's watch_next.

Loading, the headline, the date and the Fresh / Stale / No data rule live in
stock_tracker/utils/market_tiles.py, shared with the TUI. A tile spec with `extra` {label, field} appends that top-level watch_next
string as one more line. Writes dashboards/market-signals/index.html; the template is never modified.

Also writes dashboards/market-signals/artifact_index.json: the published Market Signals artifact's
`files/index.html` document, rendered from templates/artifact_page.tmpl and each watch_next's
top-level `tile` object ({dir up|down|flat|warn, arrow, label, big, chg, bar?, bar_mid?, stats
[[label, value]], watch, meta}). The pill (date, Fresh/Stale) is computed here. A graph with no
`tile` gets a headline-only tile. Push it with
`ArtifactData update --collection files --doc_id index.html --file_path <that json>` (needs the doc's `if_version`).
"""
import html
import json
import re
import sys
from datetime import date
from pathlib import Path

from stock_tracker.utils.market_tiles import STALE, Tile, date_pill, load_spec, load_tile, tile_data

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "dashboards/market-signals/templates"
OUT = ROOT / "dashboards/market-signals/index.html"
ART_OUT = ROOT / "dashboards/market-signals/artifact_index.json"
def _e(x) -> str:
    return html.escape(str(x))


def artifact_tile(tile: Tile) -> str:
    """One <section> in the published artifact's format."""
    t, body = tile.spec, tile.body
    v = tile_data(body)[0]
    stale = tile.state == STALE
    pill = date_pill(tile.date, tile.state, tile.age)
    cls = v.get("dir", "flat") if body else "flat"
    out = [f'<section class="ms-tile ms-{_e(cls)}" id="t-{_e(t["id"])}">',
           f'<div class="ms-top"><h2>{_e(t["label"])}</h2><span class="ms-pill{" ms-stale" if stale else ""}">{_e(pill)}</span></div>']
    if v:
        out.append(f'<div class="ms-dir"><span class="ms-arrow">{_e(v.get("arrow", "▬"))}</span><span>{_e(v.get("label", ""))}</span></div>')
        out.append(f'<div class="ms-big">{_e(v.get("big", "—"))}</div>')
        if v.get("chg"):
            out.append(f'<div class="ms-chg">{_e(v["chg"])}</div>')
        if v.get("bar") is not None:
            mid = "<b></b>" if v.get("bar_mid") else ""
            out.append(f'<div class="ms-bar" role="img" aria-label="{_e(v["bar"])} percent"><i style="--w:{int(v["bar"])}%"></i>{mid}</div>')
        if v.get("stats"):
            out.append('<ul class="ms-stats">' + "".join(f"<li><span>{_e(a)}</span><strong>{_e(b)}</strong></li>" for a, b in v["stats"]) + "</ul>")
        if v.get("watch"):
            out.append(f'<p class="ms-watch">{_e(v["watch"])}</p>')
        meta = v.get("meta") or ""
        meta = meta if t["skill"] in meta else f"{meta} {t['skill']}".strip()
        out.append(f'<p class="ms-meta">{_e(meta)}</p>')
    else:
        out.append(f'<div class="ms-big">{_e(tile.headline)}</div>')
        out.append(f'<p class="ms-meta">No `tile` object in watch_next yet. {_e(t["skill"])}</p>')
    out.append("</section>")
    return "\n".join(out)


def warnings(tile: Tile) -> list[str]:
    """What the run that wrote this row should fix. Publishing goes ahead regardless."""
    out = tile_data(tile.body)[1]
    if tile.date_field not in (None, "as_of"):
        out.append(f"dated {tile.date} from `{tile.date_field}` (the run), not the data: "
                   "start `as_of` with the data's YYYY-MM-DD")
    return out


def main(today: date | None = None) -> None:
    today = today or date.today()
    spec = load_spec(TPL / "tiles.json")
    page = (TPL / "index.html").read_text()
    art = []
    for t in spec["tiles"]:
        tile = load_tile(t, today)
        body, h, d = tile.body, tile.headline, tile.date or "—"
        pill = f"Stale ({tile.age}d)" if tile.state == STALE else tile.state
        art.append(artifact_tile(tile))
        for w in warnings(tile):
            print(f"warning: {t['id']}: {w}", file=sys.stderr)
        sec = re.compile(rf'(<section class="ms-tile" id="t-{re.escape(t["id"])}">.*?</section>)', re.S)
        m = sec.search(page)
        assert m, f"tile t-{t['id']} missing from template"
        s = m.group(1)
        s = re.sub(r'(<span class="ms-pill">).*?(</span>)', rf"\g<1>{pill}\g<2>", s)
        s = re.sub(r'(<div class="ms-val">).*?(</div>)', lambda x: x.group(1) + html.escape(h) + x.group(2), s)
        s = s.replace("Date: —", f"Date: {d}")
        ex = t.get("extra")
        line = body.get(ex["field"]) if ex and body else None
        if isinstance(line, str) and line.strip():
            s = s.replace("</section>", f'<p class="ms-meta">{html.escape(ex["label"])}: {html.escape(line.strip())}</p></section>')
        page = page.replace(m.group(1), s)
    page = page.replace("No readings captured yet. Each tile fills from its living-graph run.",
                        f"Filled from each graph's latest watch_next on {today.isoformat()}.")
    OUT.write_text(page)
    ap = (TPL / "artifact_page.tmpl").read_text()
    ap = ap.replace("{{sub}}", f"{spec.get('takeaway', 'Filled from each graph latest watch_next.')} Read {today.isoformat()}.").replace("{{tiles}}", "\n\n".join(art))
    ART_OUT.write_text(json.dumps({"edit": {"via": "claude", "at": today.isoformat() + "T00:00:00Z"}, "text": ap}, ensure_ascii=False))
    print(f"wrote {ART_OUT}")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
