"""Build a plain-analysis dashboard page (gold, ai-capex, dxy, fed) from a watch_next row's `plain` object.

Numbers ride as hidden data-* attributes, the page shows only the
run-authored words. Writes dashboards/plain/<key>.html (artifact body). Publish with the Artifact tool.
Run: PYTHONPATH=. uv run python scripts/fill_plain_dashboard.py gold|ai-capex|dxy|fed
"""
import html
import json
import re
import sys
from pathlib import Path

from stock_tracker.utils import watch_next_store as wn

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "dashboards/plain/templates/page.tmpl"
E = html.escape

# key -> graph row, title, accent (light, dark), chart ticker/label, tag->class, section titles
CFG = {
    "gold": dict(graph="gold-price-action-domain.json", skill="gold-price-action", url="https://claude.ai/artifact/EJvwemxyMFGv2J3oCDES8q",
                 title="Gold Price Action", acc=("#8a6a12", "#e0b84a"), chart=("GC=F", "The path, Jan to now", True),
                 sig="What is pushing it", l="Would look better if", r="Would look worse if",
                 cls={"Pushing down": "t-down", "Holding up": "t-up", "Supporting": "t-up"}),
    "ai-capex": dict(graph="ai-capex-cycle-domain.json", skill="ai-capex-cycle-n-bubble", url="https://claude.ai/artifact/5jiZjhsnGa5aWXai4QYhU2", title="AI Spending Cycle", acc=("#2d5f8b", "#7fb3e6"),
                     chart=("^SOX", "Chip index path, Jan to now"), sig="What is pushing it",
                     l="Would look better if", r="Would look worse if",
                     cls={"Points to bubble": "t-down", "Leans bubble": "t-warn", "Against": "t-up"}),
    "dxy": dict(graph="dxy-rise-signal-domain.json", skill="dxy-rise-odds-signals", url="https://claude.ai/artifact/92mpDy28E61SrMus2boZLJ", title="Dollar Outlook", acc=("#2d6a5f", "#6fd0bd"),
                chart=("DX-Y.NYB", "Dollar index path, Jan to now"), sig="What is moving it",
                l="Odds of a higher dollar rise if", r="Odds of a higher dollar fall if",
                cls={"Pushing up": "t-down", "Leans up": "t-warn", "Pushing down": "t-up", "Leans down": "t-up"}),
    "fed": dict(graph="fed-rate-hike-signal-domain.json", skill="fed-rate-hike-odds", url="https://claude.ai/artifact/A9opHYDwSHAJao98z9VTSd", title="Fed Hike Odds", acc=("#7a4a1c", "#e0a060"),
                chart=None, sig="What is behind it",
                l="A December hike gets less certain if", r="A bigger hike gets more likely if",
                cls={"Points to hike": "t-down", "Leans hike": "t-warn", "Offsets": "t-up"}),
}

# Closed vocabulary per page: the only verdict steps and signal tags a run may use (validated in main()).
ONT = {
    "gold": dict(
        scale=[("Bottoming", "Selling has stopped and a floor is forming."), ("Steadying", "Falls are slowing."),
               ("Drifting lower", "Slow decline, no panic."), ("Falling", "Steady, broad decline."),
               ("Falling hard", "Sharp decline with nothing stopping it yet.")],
        tags=[("Pushing down", "A clear drag on gold."), ("Holding up", "Not a source of stress."),
              ("Supporting", "A clear help to gold."), ("No clear read", "Data missing or mixed.")]),
    "ai-capex": dict(
        scale=[("Sound", "Spending matches demand and funding is easy."),
               ("Stretched", "Prices run ahead of demand, funding still easy."),
               ("Fragile", "A trigger is present but credit has not joined."),
               ("Cracking", "Credit and chip stocks are both breaking."),
               ("Bursting", "Spending cuts and forced selling are under way.")],
        tags=[("Points to bubble", "A clear sign of excess."), ("Leans bubble", "Tilts toward excess, not decisive."),
              ("No clear read", "Data missing or mixed."), ("Against", "Evidence the boom is sound.")]),
    "dxy": dict(
        scale=[("Lower", "Clearly more likely lower than higher in a month."), ("Leaning lower", "Tilts lower."),
               ("Even", "No edge either way."), ("Leaning higher", "Tilts higher."),
               ("Higher", "Clearly more likely higher in a month.")],
        tags=[("Pushing up", "A clear lift for the dollar."), ("Leans up", "Tilts the dollar higher."),
              ("Pushing down", "A clear drag on the dollar."), ("Leans down", "Tilts the dollar lower."),
              ("No clear read", "Data missing or mixed.")]),
    "fed": dict(
        scale=[("Hold or cut", "No hike expected."), ("Hike unlikely", "A hike is a tail risk."),
               ("Hike possible", "A hike is a live option."), ("Hike likely", "A hike is the base case."),
               ("Hike locked in", "A hike is priced as near-certain.")],
        tags=[("Points to hike", "A clear reason to hike."), ("Leans hike", "Tilts toward a hike."),
              ("Offsets", "Argues against a hike or a bigger one."), ("No clear read", "Data missing or mixed.")]),
}


def chart(c, label, peak=False):
    w, h = 900, 200
    lo, hi = c.min(), c.max()
    x = lambda i: 8 + i * (w - 16) / (len(c) - 1)
    y = lambda v: 14 + (hi - v) * (h - 40) / (hi - lo)
    pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(c))
    ex, ey = x(len(c) - 1), y(c.iloc[-1])
    pk = int(c.values.argmax())
    pm = (f'<circle cx="{x(pk):.1f}" cy="{y(c.iloc[pk]):.1f}" r="4" fill="var(--acc)"/>'
          f'<text x="{x(pk) + 8:.1f}" y="{y(c.iloc[pk]) + 4:.1f}" font-size="13" fill="var(--mute)">Peak</text>') if peak else ""
    t = f'<text x="{ex - 10:.1f}" y="{ey - 10:.1f}" text-anchor="end" font-size="13" fill="var(--mute)">Now</text>'
    return (f'<div class="box"><h2>{E(label)}</h2><svg viewBox="0 0 {w} {h}" role="img" aria-label="{E(label)}, no scale">'
            f'<polyline points="{pts}" fill="none" stroke="var(--acc)" stroke-width="2.5"/>'
            f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="5" fill="var(--acc)"/>{pm}{t}</svg></div>')


def prob_chart(series):
    """series = {"dates": [YYYY-MM-DD], "lines": [[name, [p...], css-color-var]]}; x by calendar date, y 40-100%."""
    from datetime import date
    w, h, l, r, t, b = 900, 220, 44, 12, 14, 30
    ds = [date.fromisoformat(d) for d in series["dates"]]
    d0, span = ds[0], max((ds[-1] - ds[0]).days, 1)
    x = lambda d: l + (d - d0).days * (w - l - r) / span
    y = lambda v: t + (1.0 - v) * (h - t - b) / 0.6
    out = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Model probabilities over time">']
    for g in (0.5, 0.75, 1.0):
        out.append(f'<line x1="{l}" x2="{w - r}" y1="{y(g):.1f}" y2="{y(g):.1f}" stroke="var(--line)"/>'
                   f'<text x="{l - 6}" y="{y(g) + 4:.1f}" text-anchor="end" font-size="11" fill="var(--mute)">{int(g * 100)}%</text>')
    for d in ds:
        out.append(f'<text x="{x(d):.1f}" y="{h - 8}" text-anchor="middle" font-size="10" fill="var(--mute)">{d.strftime("%m-%d")}</text>')
    for name, vals, col in series["lines"]:
        pts = [(x(date.fromisoformat(d)), y(v), v) for d, v in zip(series["dates"], vals) if v is not None]
        out.append(f'<polyline points="{" ".join(f"{a:.1f},{c:.1f}" for a, c, _ in pts)}" fill="none" stroke="var({col})" stroke-width="2.2"/>')
        for i, (a, c, v) in enumerate(pts):
            out.append(f'<circle cx="{a:.1f}" cy="{c:.1f}" r="3.5" fill="var({col})"/>')
            if i in (0, len(pts) - 1) or abs(v - pts[i - 1][2]) > 0.1:
                out.append(f'<text x="{a:.1f}" y="{c - 8:.1f}" text-anchor="middle" font-size="11" fill="var({col})">{round(v * 100)}%</text>')
    lg = "".join(f'<tspan fill="var({c})">&#9679; {E(n)}&#160;&#160;</tspan>' for n, _, c in series["lines"])
    out.append(f'<text x="{l}" y="{h - 20}" font-size="11">{lg}</text></svg>')
    return "".join(out)


def intent(key, cfg):
    return json.dumps({
        "for": "Claude, not viewers. Instructions to refresh this page; never shown.",
        "when": f"After each /{cfg['skill']} run, before closing out.",
        "steps": [
            f"Author the run's `plain` object in the watch_next row {cfg['graph']} (keys: scale, level, headline, story, signals [name, tag, one plain sentence, data dict], better, worse, next, data; optional check {{text, stats [label, value, plain note], data}} = the factor-graph cross-check; its probabilities are a summary signal and ARE shown in stats). Write words from the run's numbers; keep tag vocabulary: {', '.join(cfg['cls'])}, No clear read.",
            f"PYTHONPATH=. uv run python scripts/fill_plain_dashboard.py {key}",
            f"First call Artifact action=read url={cfg['url']}; a publish from a session that has not read it is refused.",
            f"Publish dashboards/plain/{key}.html with Artifact url={cfg['url']} (same URL, omit icon). If refused, merge from the saved live copy; never resend unchanged.",
        ],
        "vocabulary": {"scale": [n for n, _ in ONT[key]["scale"]], "tags": [n for n, _ in ONT[key]["tags"]],
                       "note": "Closed set. fill_plain_dashboard.py fails on any other term; extend ONT in the script and the page together."},
        "rules": ["Visible page shows only plain words and an unscaled chart; numbers stay in data-* attributes.",
                  "Hidden is not private: put nothing in data-* you would not share with the link.",
                  "Never edit the html by hand; edit the row or dashboards/plain/templates/page.tmpl."],
    }).replace("</", "<\\/")


def ontology(key, cfg):
    o = ONT[key]
    sc = "".join(f'<li><b>{E(n)}</b> {E(m)}</li>' for n, m in o["scale"])
    tg = "".join(f'<li><span class="tag {cfg["cls"].get(n, "t-none")}">{E(n)}</span> {E(m)}</li>' for n, m in o["tags"])
    return (f'<div class="box"><h2>Terms used on this page</h2><div class="two"><div><h2>Verdict, in order</h2><ol class="ont">{sc}</ol></div>'
            f'<div><h2>Signal tags</h2><ul class="ont">{tg}</ul></div></div>'
            f'<div class="sub">These are the only terms a run may use. Each signal also names its own data in hidden attributes.</div></div>')


def main(key):
    cfg = CFG[key]
    r = wn.read(cfg["graph"])
    h = wn.history(cfg["graph"], 1)[0]
    row = h.get("id") or h.get("row") or ""
    p = r["plain"]
    scale = "".join(f'<div class="{"on" if i == p["level"] else ""}">{E(n)}</div>' for i, n in enumerate(p["scale"]))
    o = ONT[key]
    assert p["scale"] == [n for n, _ in o["scale"]], "scale outside the closed vocabulary"
    bad = {b for _, b, _, _ in p["signals"]} - {n for n, _ in o["tags"]}
    assert not bad, f"tags outside the closed vocabulary: {bad}"
    attrs = lambda m: " ".join(f'data-{k.replace("_", "-")}="{E(str(v))}"' for k, v in m.items())
    sig = "".join(f'<div class="sig" {attrs(m)}><b>{E(a)}</b><span class="tag {cfg["cls"].get(b, "t-none")}">{E(b)}</span>'
                  f'<span class="why">{E(w)}</span></div>' for a, b, w, m in p["signals"])
    box = ""
    if cfg["chart"]:
        import yfinance as yf
        c = yf.download(cfg["chart"][0], period="1y", progress=False, auto_adjust=False)["Close"].squeeze().dropna()
        box = chart(c[c.index >= "2026-01-01"], cfg["chart"][1], len(cfg["chart"]) > 2)
    sub = {"TITLE": E(cfg["title"]), "ACC_L": cfg["acc"][0], "ACC_D": cfg["acc"][1], "AS_OF": E(r.get("updated", "")),
           "ROW": E(str(row)), "ONTOLOGY": ontology(key, cfg), "INTENT": intent(key, cfg), "DATA": attrs(p.get("data", {})), "HEADLINE": E(p["headline"]), "SCALE": scale,
           "STORY": E(p["story"]), "CHARTBOX": box, "SIGTITLE": cfg["sig"], "SIGNALS": sig, "LTITLE": cfg["l"],
           "RTITLE": cfg["r"], "BETTER": E(p["better"]), "WORSE": E(p["worse"]), "NEXT": E(p["next"])}
    ck = p.get("check")
    st = "".join(f'<div class="sig"><b>{E(a)}</b><span class="tag t-warn">{E(v)}</span><span class="why">{E(w)}</span></div>'
                 for a, v, w in (ck or {}).get("stats", []))
    sr = (f'<h2 style="margin-top:14px">{E(ck["series"].get("title", "Over the last two months"))}</h2>' + prob_chart(ck["series"])
          + f'<div class="sub">{E(ck["series"].get("note", ""))}</div>') if ck and ck.get("series") else ""
    sub["CHECKBOX"] = (f'<div class="box" {attrs(ck.get("data", {}))}><h2>Model cross-check</h2><p>{E(ck["text"])}</p>{st}{sr}</div>' if ck else "")
    page = TPL.read_text()
    for k, v in sub.items():
        page = page.replace("{{" + k + "}}", v)
    assert not re.search(r"\{\{[A-Z_]+\}\}", page)
    out = ROOT / f"dashboards/plain/{key}.html"
    out.write_text(page)
    print(out, len(page))


if __name__ == "__main__":
    main(sys.argv[1])
