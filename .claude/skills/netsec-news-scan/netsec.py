#!/usr/bin/env python3
"""Helper for the netsec-news-scan skill: query the company/subdomain graph,
generate search queries, and keep a deduped findings log.

stdlib only. Everything lives in graph.json next to this file: subdomains,
companies, acquisitions, and news items as event nodes (events[]).
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GRAPH = HERE / "graph.json"
CONCEPTS = HERE / "concepts.json"
LAST_RUN = HERE / "last_run.json"  # {finished_at, report}: written by finish-run, read by gate
MIN_GAP_HOURS = 24

# Per-subdomain search terms, appended to company names / used standalone.
TOPIC_TERMS = {
    "pki_ca": ["certificate authority", "root program", "CA/Browser Forum", "TLS certificate validity", "distrust"],
    "pqc": ["post-quantum", "ML-KEM", "ML-DSA", "Merkle Tree Certificates"],
    "sase_sse": ["SASE", "zero trust network access"],
    "ngfw": ["firewall"],
    "waf_ddos_cdn": ["DDoS", "WAF"],
    "dns_security": ["DNS security", "DNSSEC"],
    "endpoint_xdr": ["EDR", "XDR"],
    "siem_soar": ["SIEM", "SOC platform"],
    "mdr_services": ["MDR"],
    "threat_intel": ["threat intelligence"],
    "exposure_mgmt": ["exposure management", "vulnerability management"],
    "iam": ["identity security", "passkeys"],
    "pam": ["privileged access"],
    "secrets_keys": ["HSM", "key management", "secrets management"],
    "cnapp": ["cloud security CNAPP"],
    "appsec_supply_chain": ["software supply chain security"],
    "api_security": ["API security"],
    "data_security": ["DSPM", "data security"],
    "email_security": ["email security"],
    "ot_iot": ["OT security", "IoT security"],
    "ai_security": ["AI agent security", "AI security"],
    "browser_security": ["enterprise browser"],
    "quantum_threat": ["logical qubits error correction", "cryptographically relevant quantum computer", "RSA-2048 qubit estimate"],
    "qkd_quantum_networking": ["quantum key distribution", "quantum network"],
    "confidential_computing": ["confidential computing", "GPU TEE attestation"],
    "privacy_enhancing": ["fully homomorphic encryption", "zero-knowledge proof identity"],
}
EVENT_TERMS = ["acquires", "acquisition", "launches", "raises funding", "partnership", "becomes"]


def load_graph():
    return json.loads(GRAPH.read_text())


def load_concepts():
    return json.loads(CONCEPTS.read_text())


def save_graph(g):
    GRAPH.write_text(json.dumps(g, indent=1, ensure_ascii=False) + "\n")


def finding_id(company, type_, headline):
    norm = re.sub(r"[^a-z0-9]+", " ", headline.lower()).strip()
    return "ev_" + hashlib.sha1(f"{company}|{type_}|{norm}".encode()).hexdigest()[:10]


def cmd_show(a):
    g = load_graph()
    sd = {s["id"]: s for s in g["subdomains"]}
    comps = {c["id"]: c for c in g["companies"]}
    if a.subdomain:
        if a.subdomain not in sd:
            sys.exit(f"unknown subdomain {a.subdomain}; one of: {', '.join(sd)}")
        print(f"## {sd[a.subdomain]['label']}" + (f"  [{sd[a.subdomain]['maturity']}]" if sd[a.subdomain].get("maturity") else ""))
        for w in ("primary", "secondary"):
            names = [c["name"] for c in g["companies"] if a.subdomain in c[w]]
            print(f"- {w}: {', '.join(names) or '—'}")
        return
    if a.company:
        c = comps.get(a.company) or sys.exit(f"unknown company {a.company}")
        print(f"## {c['name']} ({c['ticker'] or 'private'})")
        for w in ("primary", "secondary"):
            print(f"- {w}: {', '.join(sd[s]['label'] for s in c[w]) or '—'}")
        for x in g["acquisitions"]:
            if a.company in (x["target"], x["acquirer"]):
                print(f"- deal: {x['target']} -> {x['acquirer']} [{x['status']} {x['date']}]")
        return
    # matrix summary
    for s in g["subdomains"]:
        p = [c["name"] for c in g["companies"] if s["id"] in c["primary"]]
        print(f"{s['id']:<20} {len(p):>2} primary  {', '.join(p)}")


def mermaid_concepts(a):
    cg, g = load_concepts(), load_graph()
    keep = {c["id"] for c in cg["concepts"] if not a.subdomain or a.subdomain in c["subdomains"]}
    # pull in direct neighbours so a filtered view still shows context
    keep |= {x for s_, _, d in cg["edges"] for x in (s_, d) if s_ in keep or d in keep}
    out = ["graph LR"]
    for c in cg["concepts"]:
        if c["id"] in keep:
            shape = f'{c["id"]}[/"{c["label"]}"/]' if c["kind"] == "problem" else f'{c["id"]}(["{c["label"]}"])'
            out.append(f"  {shape}")
    out += [f"  {s_} -- {r} --> {d}" for s_, r, d in cg["edges"] if s_ in keep and d in keep]
    if a.events_days:
        for e in recent_events(g, a.events_days):
            hits = [x for x in e.get("concepts", []) if x in keep]
            if hits:
                label = e["headline"].replace('"', "'")[:60]
                out.append(f'  {e["id"]}{{{{"{e["date"]}: {label}"}}}}')
                out += [f"  {e['id']} -. mentions .-> {x}" for x in hits]
    print("\n".join(out))


def cmd_mermaid(a):
    if a.concepts:
        return mermaid_concepts(a)
    g = load_graph()
    out = ["graph LR"]
    for grp in g["groups"]:
        if a.group and grp["id"] != a.group:
            continue
        out.append(f'  subgraph {grp["id"]}["{grp["label"]}"]')
        for s in g["subdomains"]:
            if s["group"] == grp["id"]:
                out.append(f'    {s["id"]}(["{s["label"]}"])')
        out.append("  end")
    keep = {s["id"] for s in g["subdomains"] if not a.group or s["group"] == a.group}
    shown = set()
    for c in g["companies"]:
        edges = [(s, "-->") for s in c["primary"] if s in keep]
        if not a.primary_only:
            edges += [(s, "-.->") for s in c["secondary"] if s in keep]
        if not edges:
            continue
        shown.add(c["id"])
        out.append(f'  {c["id"]}["{c["name"]}"]')
        out += [f"  {c['id']} {arrow} {s}" for s, arrow in edges]
    for x in g["acquisitions"]:
        if x["acquirer"] and (not a.group or {x["target"], x["acquirer"]} & shown):
            out.append(f'  {x["target"]} == "acq {x["status"]}" ==> {x["acquirer"]}')
    if a.events_days:
        for e in recent_events(g, a.events_days):
            label = e["headline"].replace('"', "'")[:60]
            out.append(f'  {e["id"]}{{{{"{e["date"]}: {label}"}}}}')
            out.append(f"  {e['id']} -. about .-> {e['company']}")
            out += [f"  {e['id']} -. touches .-> {s}" for s in e["subdomains"] if s in keep]
    print("\n".join(out))


def cmd_queries(a):
    g = load_graph()
    year = dt.date.today().year
    month = dt.date.today().strftime("%B %Y")
    allsd = {s["id"]: s for s in g["subdomains"]}
    if a.subdomain:
        subs = [a.subdomain]
    elif a.emerging:
        subs = [i for i, s in allsd.items() if s["group"] == "emerging"]
    else:
        subs = list(allsd)
    qs = []
    # broad sweeps first: these catch companies not in the graph
    qs += [f"cybersecurity acquisition announced {month}", f"cybersecurity funding round {month}",
           f"network security new product launch {month}"]
    for s in subs:
        terms = TOPIC_TERMS.get(s, [])
        if terms:
            qs.append(f"{terms[0]} news {month}")
        if allsd[s]["group"] == "emerging":
            # news here comes from labs and standards bodies, not just vendors: every term, no names
            qs += [f"{t} {month}" for t in terms[1:]]
        names = [c["name"].split(" (")[0] for c in g["companies"] if s in c["primary"]]
        for n in names[: a.per_subdomain]:
            qs.append(f"{n} {terms[0] if terms else ''} announcement {year}".replace("  ", " "))
    if a.concepts:
        for c in load_concepts()["concepts"]:
            if c["maturity"] != "mainstream" and (not a.subdomain or a.subdomain in c["subdomains"]):
                qs += [f"{t} {month}" for t in c["search_terms"][:1]]
    seen = set()
    for q in qs:
        if q not in seen:
            seen.add(q)
            print(q)


def cmd_log(a):
    g = load_graph()
    valid_c = {c["id"] for c in g["companies"]}
    valid_s = {s["id"] for s in g["subdomains"]}
    subs = [s for s in (a.subdomains or "").split(",") if s]
    bad = [s for s in subs if s not in valid_s]
    if bad:
        sys.exit(f"unknown subdomains {bad}")
    if a.company not in valid_c:
        print(f"note: '{a.company}' not in graph — add it to companies[] if it will recur", file=sys.stderr)
    if a.type not in g["meta"]["event_types"]:
        sys.exit(f"type must be one of {g['meta']['event_types']}")
    known = {c["id"] for c in load_concepts()["concepts"]}
    concepts = [c for c in (a.concepts or "").split(",") if c]
    missing = [c for c in concepts if c not in known]
    if missing:
        sys.exit(f"unknown concepts {missing}: add them to concepts.json first (definition + edges)")
    fid = finding_id(a.company, a.type, a.headline)
    events = g.setdefault("events", [])
    dup = next((e for e in events if e["id"] == fid or (a.url and e.get("url") == a.url)), None)
    if dup and not a.update:
        print(f"duplicate of {dup['id']}: {dup['headline']} (pass --update to overwrite status/detail)")
        return
    ev = {"id": dup["id"] if dup else fid, "date": a.date, "company": a.company, "type": a.type,
          "subdomains": subs, "concepts": concepts, "status": a.status, "headline": a.headline, "detail": a.detail or "",
          "url": a.url or "", "pki_relevance": a.pki_relevance, "logged_at": dt.date.today().isoformat()}
    if dup:
        events[events.index(dup)] = ev
    else:
        events.append(ev)
    events.sort(key=lambda e: e["date"], reverse=True)
    save_graph(g)
    print(f"{'updated' if dup else 'logged'} {ev['id']}")


def recent_events(g, days):
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    return [e for e in g.get("events", []) if e["date"] >= since]


def cmd_recent(a):
    rows = recent_events(load_graph(), a.days)
    if a.json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return
    print("| date | company | type | status | PKI | headline |\n|---|---|---|---|---|---|")
    for e in rows:
        h = f"[{e['headline']}]({e['url']})" if e["url"] else e["headline"]
        print(f"| {e['date']} | {e['company']} | {e['type']} | {e['status']} | {e['pki_relevance']} | {h} |")


def cmd_last_run(a):
    g = load_graph()
    ev = g.get("events", [])
    print(f"last logged: {max((e['logged_at'] for e in ev), default='never')}  total events: {len(ev)}  graph as_of: {g['meta']['as_of']}")


def cmd_gate(a):
    """Exit 0 if a new scan may run; otherwise print the last report and exit 3."""
    if not LAST_RUN.exists():
        print("ok: no previous run recorded")
        return
    last = json.loads(LAST_RUN.read_text())
    finished = dt.datetime.fromisoformat(last["finished_at"])
    age_h = (dt.datetime.now(dt.timezone.utc) - finished).total_seconds() / 3600
    if age_h >= MIN_GAP_HOURS or a.force:
        print(f"ok: last run {finished:%Y-%m-%d %H:%M} UTC ({age_h:.1f}h ago)" + (" [forced]" if a.force and age_h < MIN_GAP_HOURS else ""))
        return
    nxt = finished + dt.timedelta(hours=MIN_GAP_HOURS)
    print(f"SKIP: last run {finished:%Y-%m-%d %H:%M} UTC ({age_h:.1f}h ago); next allowed after {nxt:%Y-%m-%d %H:%M} UTC.")
    print("Last run's report follows.\n")
    print(last["report"])
    sys.exit(3)


def cmd_finish_run(a):
    """Record the run's end time and save its report (the markdown file at --report)."""
    report = Path(a.report).read_text()
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    LAST_RUN.write_text(json.dumps({"finished_at": now.isoformat(), "report": report}, indent=1, ensure_ascii=False) + "\n")
    print(f"recorded run at {now:%Y-%m-%d %H:%M} UTC ({len(report)} chars of report)")


def cmd_horizon(a):
    """Emerging-tech view: maturity, who's building it, where to watch, recent events."""
    g = load_graph()
    evs = recent_events(g, a.days)
    for s in g["subdomains"]:
        if not s.get("maturity"):
            continue
        print(f"## {s['label']}  [{s['maturity']}]")
        for w in ("primary", "secondary"):
            names = [c["name"] for c in g["companies"] if s["id"] in c[w]]
            print(f"- {w}: {', '.join(names) or '—'}")
        for src in s.get("watch_sources", []):
            print(f"- watch: {src}")
        for e in evs:
            if s["id"] in e["subdomains"]:
                print(f"- {e['date']} [{e['type']}/{e['status']}] {e['headline']}")
        print()


def cmd_concepts(a):
    cg = load_concepts()
    for c in cg["concepts"]:
        if a.subdomain and a.subdomain not in c["subdomains"]:
            continue
        print(f"{c['id']:<28} {c['kind']:<13} {c['maturity']:<15} {c['label']}")


def cmd_concept(a):
    cg, g = load_concepts(), load_graph()
    c = next((x for x in cg["concepts"] if x["id"] == a.id), None) or sys.exit(f"unknown concept {a.id}")
    print(f"## {c['label']}  [{c['kind']}, {c['maturity']}]\n{c['definition']}\n- subdomains: {', '.join(c['subdomains'])}")
    for s_, r, d in cg["edges"]:
        if s_ == a.id:
            print(f"- {r} -> {d}")
        elif d == a.id:
            print(f"- <- {r} {s_}")
    evs = [e for e in g.get("events", []) if a.id in e.get("concepts", [])]
    for e in evs:
        print(f"- event {e['date']} {e['company']}: {e['headline']}")
    cos = sorted({e["company"] for e in evs})
    if cos:
        print(f"- companies in the news on this: {', '.join(cos)}")


def cmd_validate(a):
    g = load_graph()
    sd = {s["id"] for s in g["subdomains"]}
    cids = {c["id"] for c in g["companies"]}
    errs = []
    for c in g["companies"]:
        errs += [f"{c['id']}: unknown subdomain {s}" for s in c["primary"] + c["secondary"] if s not in sd]
        errs += [f"{c['id']}: {s} both primary and secondary" for s in set(c["primary"]) & set(c["secondary"])]
    for x in g["acquisitions"]:
        errs += [f"deal: unknown company {i}" for i in (x["target"], x["acquirer"]) if i and i not in cids]
    for e in g.get("events", []):
        errs += [f"{e['id']}: unknown subdomain {s}" for s in e["subdomains"] if s not in sd]
    cg = load_concepts()
    cids_ = {c["id"] for c in cg["concepts"]}
    for c in cg["concepts"]:
        errs += [f"concept {c['id']}: unknown subdomain {x}" for x in c["subdomains"] if x not in sd]
        errs += [f"concept {c['id']}: unknown kind {c['kind']}" for _ in [0] if c["kind"] not in cg["meta"]["kinds"]]
    for s_, r, d in cg["edges"]:
        errs += [f"concept edge {s_} {r} {d}: unknown end" for _ in [0] if s_ not in cids_ or d not in cids_]
        errs += [f"concept edge {s_} {r} {d}: unknown rel" for _ in [0] if r not in cg["meta"]["rels"]]
    for e in g.get("events", []):
        errs += [f"{e['id']}: unknown concept {x}" for x in e.get("concepts", []) if x not in cids_]
    levels = g["meta"]["maturity_levels"]
    errs += [f"{s['id']}: bad maturity {s['maturity']}" for s in g["subdomains"] if s.get("maturity") and s["maturity"] not in levels]
    orphan = [s for s in sd if not any(s in c["primary"] for c in g["companies"])]
    print("\n".join(errs) or "ok")
    if orphan:
        print(f"subdomains with no primary vendor: {orphan}")
    pending = [f"{x['target']}->{x['acquirer']} ({x['status']})" for x in g["acquisitions"] if x["status"] != "closed"]
    if pending:
        print(f"deals to re-verify: {pending}")
    sys.exit(1 if errs else 0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("show"); s.add_argument("--subdomain"); s.add_argument("--company"); s.set_defaults(f=cmd_show)
    s = sp.add_parser("mermaid"); s.add_argument("--group"); s.add_argument("--primary-only", action="store_true"); s.add_argument("--events-days", type=int, default=0)
    s.add_argument("--concepts", action="store_true"); s.add_argument("--subdomain"); s.set_defaults(f=cmd_mermaid)
    s = sp.add_parser("queries"); s.add_argument("--subdomain"); s.add_argument("--per-subdomain", type=int, default=2); s.add_argument("--emerging", action="store_true"); s.add_argument("--concepts", action="store_true"); s.set_defaults(f=cmd_queries)
    s = sp.add_parser("log")
    s.add_argument("--company", required=True); s.add_argument("--type", required=True)
    s.add_argument("--headline", required=True); s.add_argument("--date", required=True)
    s.add_argument("--subdomains", default=""); s.add_argument("--concepts", default=""); s.add_argument("--status", default="announced")
    s.add_argument("--detail"); s.add_argument("--url")
    s.add_argument("--pki-relevance", choices=["high", "medium", "low", "none"], default="none")
    s.add_argument("--update", action="store_true"); s.set_defaults(f=cmd_log)
    s = sp.add_parser("recent"); s.add_argument("--days", type=int, default=30); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_recent)
    s = sp.add_parser("last-run"); s.set_defaults(f=cmd_last_run)
    s = sp.add_parser("gate"); s.add_argument("--force", action="store_true"); s.set_defaults(f=cmd_gate)
    s = sp.add_parser("finish-run"); s.add_argument("--report", required=True); s.set_defaults(f=cmd_finish_run)
    s = sp.add_parser("horizon"); s.add_argument("--days", type=int, default=180); s.set_defaults(f=cmd_horizon)
    s = sp.add_parser("concepts"); s.add_argument("--subdomain"); s.set_defaults(f=cmd_concepts)
    s = sp.add_parser("concept"); s.add_argument("id"); s.set_defaults(f=cmd_concept)
    s = sp.add_parser("validate"); s.set_defaults(f=cmd_validate)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
