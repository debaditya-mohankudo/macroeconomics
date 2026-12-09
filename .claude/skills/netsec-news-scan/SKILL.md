---
name: netsec-news-scan
description: Scan for news across network-security and cybersecurity vendors and frontier security tech — strategic initiatives, acquisitions, funding/IPOs, new capabilities (e.g. "Cloudflare becomes a public CA"), and emerging-tech milestones (post-quantum crypto, quantum-computing threat timeline, QKD, confidential computing, FHE/ZK) — classify each item against a company→subdomain graph, and log it as an event node in that graph. Use when asked to "scan netsec news", "any new cybersecurity acquisitions", "what's new in the security market", "any quantum / PQC news", "how close is a quantum threat to RSA", "run the netsec news scan", or "which vendors play in <subdomain>".
user-invocable: true
updated: 2026-10-14
---

# Netsec news scan

## Intent

The reader wants to know what actually changed in who competes where, and how near the emerging threats are. A rumour must never read as a fact, and "nothing significant since the last scan" is a valid result; do not pad it.

Everything lives in one file, `~/.claude/skills/netsec-news-scan/graph.json`:

| Section | What it is |
|---|---|
| `subdomains[]` | 26 subdomains in 6 groups (network, endpoint/ops, identity/PKI/trust, cloud/app/data, specialized, **emerging**). Emerging ones also carry `maturity` (research → standardizing → early_adoption → mainstream) and `watch_sources` (labs, standards bodies) |
| `companies[]` | ~70 vendors, including quantum hardware, QKD, PQC, FHE and confidential-computing companies, each with `primary` (its core business) and `secondary` subdomains → `FOCUSES_ON` edges |
| `acquisitions[]` | `ACQUIRED_BY` edges with `status` closed / announced / reported |
| `events[]` | news items as nodes: `ABOUT` → company, `TOUCHES` → subdomains, `MENTIONS` → concepts |

The concept domain lives in its own file, `concepts.json`. It holds ~30 technical concepts the news is *about* (Merkle Tree Certificates, ACME/ARI, CT, 47-day certs, ML-KEM/ML-DSA, hybrid TLS, harvest-now-decrypt-later, CRQC, logical qubits, TEE attestation, ZK proofs, non-human identity …). Each concept has a `kind` (protocol / standard / algorithm / technique / policy / threat_model / problem), a `maturity`, a one-line `definition` and `search_terms`. Concepts link to each other through typed `edges` (BUILDS_ON, REPLACES, MITIGATES, THREATENS, CAUSES, REQUIRES, ENABLES) and to subdomains. Example: Cloudflare's CA event → MENTIONS `merkle_tree_certificates`, which BUILDS_ON `certificate_transparency` and MITIGATES `pq_signature_overhead`, which ML-DSA CAUSES.

`netsec.py` (stdlib only) next to this file does all reads and writes. Edit the JSON by hand only for `companies[]` / `acquisitions[]` / `subdomains[]`. Always write events through `log`, which is what dedups them.

```bash
N=~/.claude/skills/netsec-news-scan/netsec.py
python3 $N show                         # subdomain → primary vendors matrix
python3 $N show --subdomain pki_ca      # who plays in a subdomain
python3 $N show --company cloudflare    # a vendor's footprint + deals
python3 $N mermaid [--group identity_trust] [--primary-only] [--events-days 30]
python3 $N queries [--subdomain X | --emerging] [--per-subdomain 2]
python3 $N horizon [--days 180]          # emerging tech: maturity, builders, watch sources, recent events
python3 $N concepts [--subdomain pki_ca] # list concepts
python3 $N concept merkle_tree_certificates   # definition, typed links, events + companies mentioning it
python3 $N mermaid --concepts [--subdomain X] [--events-days 90]   # concept graph (+ events that mention them)
python3 $N queries --concepts [--subdomain X]  # add searches for non-mainstream concepts
python3 $N log --company X --type T --date YYYY-MM-DD --headline "..." \
    --subdomains a,b --status announced --url ... --detail "..." --pki-relevance high
python3 $N recent --days 30 [--json]
python3 $N last-run
python3 $N gate [--force]                # exit 3 + print last report if a scan ran <24h ago
python3 $N finish-run --report <file.md> # record run time + save the report gate replays
python3 $N validate
```

## Running a scan

0. **Gate (at most one scan per 24 hours).** Run `gate` first. If it exits 3, a scan already ran in the last 24 hours. Don't search or write anything. Show the user the report it printed, say when that run happened and when the next one is allowed, and stop. Pass `--force` only when the user explicitly asks to re-run anyway.

1. **Pre-flight.** Run `last-run` and `recent --days 45` so you know what's already logged and how long the gap is. Run `validate`. Every deal it lists under "deals to re-verify" gets one search this run. Also read the rolling vault note, `mac vault read "Security/Netsec News Scan/Netsec News Scan.md"`: its **Open items** and **Scan log** hold findings (checked-and-unconfirmed items, open gaps, concepts added) that `recent` doesn't. Don't list the vault folder. Don't re-check what the note already settled unless it flagged the item as unverified.

2. **Generate queries.** For a full sweep, run `queries`. A full sweep already includes the emerging subdomains. For a frontier-tech-only pass ("any quantum news?"), run `queries --emerging` and start from `horizon`. For a focused one, run `queries --subdomain <id>`. If the user names a theme ("PKI news", "SASE"), map it to subdomain ids with `show`. The three broad queries at the top catch companies that aren't in the graph yet, so never drop them.

3. **Search.** Use `WebSearch` in `standard` mode, sending all queries in the same turn. Switch to `extended` only when a result is thin or a deal status is in conflict. For PKI/trust (`pki_ca`, `pqc`), also check these primary sources, since they carry the events that matter most and that the press reports late:
   - Chrome Root Program / Mozilla `dev-security-policy` / Apple & Microsoft root-program announcements (new CA inclusions, distrusts)
   - CA/Browser Forum ballots (validity cuts, DCV changes)
   - IETF ACME / LAMPS drafts that reach RFC

   Good aggregators: SecurityWeek's weekly M&A tracker, Help Net Security's funding roundup, The Record, Dark Reading, BleepingComputer.

4. **Triage.** Keep only the `meta.event_types`: acquisition, funding, ipo, new_capability, product_launch, partnership, standards_regulatory, divestiture.
   - `new_capability` means a vendor **entering a subdomain it wasn't in**. This is the Cloudflare-becomes-a-CA pattern and the highest-signal type, so look for it on purpose. Ask: "does this edge exist in the graph yet?"
   - Skip breach reports, CVE advisories and routine feature releases, unless they trigger a strategic move (a distrust, a forced divestiture).
   - Set `--pki-relevance` to `high` when the item changes the CA / certificate / machine-identity / PQC competitive picture, and to `medium` when it's adjacent (identity, HSM, DNS).
   - Every item needs a primary-source or reputable URL and a date. If sources disagree, use `--status reported` and say so in `--detail`.

5. **Write to the graph.**
   - **Tag concepts first.** For each item, ask "what technical idea is this news actually about?" and pass `--concepts a,b` to `log`. If a concept isn't in `concepts.json`, `log` refuses it. Add it there first with a one-line definition (what it is plus why it matters), its subdomains, and at least one typed edge to an existing concept. A concept with no edges explains nothing. New concepts are the most useful output of a scan, so be on the lookout for them.
   - `log` each item. On a duplicate, use `--update` only if the status moved (announced → closed).
   - Acquisition: also add or update the `acquisitions[]` entry. When it closes, fold the target's subdomains into the acquirer's `secondary` if they're new, and append to `historical_rollups` once it's old news.
   - `new_capability`: add the subdomain to that company's `secondary` (or `primary` if it's now core).
   - A new vendor that appears in two or more events: add it to `companies[]`. One-off mentions stay as event-only company ids. Exception: both sides of an `acquisitions[]` entry must be in `companies[]`, or `validate` fails.
   - A theme that keeps showing up with no subdomain to hold it: propose a new subdomain to the user. Don't add one silently.
   - Bump `meta.as_of`, then run `validate` again (it must print `ok`).

6. **Report.** Show one table, sorted by PKI relevance and then by date: date · company · type · subdomains · status · headline (linked). Below it, add a short **Graph changes** list: new edges, deal status flips, companies added. Then a **Concepts in play** list: every concept that's new this run or mentioned by 2+ events, each with its one-line definition and the chain it sits in (e.g. "MTC → mitigates PQ signature overhead ← caused by ML-DSA"). Use `concept <id>` to pull the chain. If the user wants a picture, run `mermaid --events-days <gap> --group <relevant>`. End with a Sources list.

7. **Record the run.** Write the exact report you showed the user to a markdown file in your scratchpad, then run `finish-run --report <file>`. This starts the 24-hour window, and `gate` replays this report until it ends. Every completed scan records, including focused and `--force` runs.

   Then update the one rolling vault note, `Security/Netsec News Scan/Netsec News Scan.md`. Never create a dated note: most scans have little news. Read the note, rebuild it, and write the whole file back with `mac vault write` (quoted heredoc, closing `EOF` at column 0; content is positional). It overwrites, so carry every existing section over. Frontmatter: `tags: [security, netsec-news-scan]`, `date:` today. Sections:
   - **Open items**: unclosed deals, action dates, unverified or seen-not-logged items, gaps. Rewrite each run; drop an item only once it is settled, and say how in that run's log entry.
   - **Threat clock**: the current read, rewritten each run.
   - **Scan log**: newest first, one `### YYYY-MM-DD` entry per scan (replace it if today's exists). With news: the report table, graph changes, new concepts, any extra material, and sources. Without news: one line, "Nothing new."

   The vault note is the long-term record, and step 1 reads it next time.

## Emerging tech (quantum etc.)

News in the `emerging` group mostly comes from labs, standards bodies and arXiv, not vendor press. So for each emerging subdomain, check its `watch_sources` as well as running the generated queries. What to log:

- **`research_milestone`**: a logical-qubit / error-correction demo, or a new resource estimate for breaking RSA-2048 or ECC-256. For estimates, put the qubit count and the attack time in `--detail` and say whether it's physical or logical qubits, because sources mix the two up. A company id that isn't in the graph (a university lab) is fine here.
- **`standards_regulatory`**: NIST FIPS publications (206 FN-DSA, HQC), NIST IR 8547 deprecation dates, CNSA 2.0 milestones, IETF RFCs (hybrid TLS, PQ certs, Merkle Tree Certificates), root-program PQ policy.
- **`initiative`**: a big vendor or government committing to a PQC migration date (e.g. Microsoft's 2029 target).

When you report on emerging tech, give a short **threat-clock read** for `quantum_threat`. Compare this run's lowest credible RSA-2048 / ECC-256 qubit estimate with the previous one in `events[]`, and the best demonstrated logical-qubit count with the previous one. Then say in one line whether the gap closed, held or widened. That's the signal behind PQC urgency, and it decides `--pki-relevance` for every quantum item.

**Maturity changes count as graph changes.** If the evidence moves a subdomain up a stage (e.g. FIPS 206 finalised, or a QKD network going commercial), edit its `maturity` and list the change under **Graph changes**. Never move one down without a cited reason.

## Notes

- **Coverage bias:** the graph was seeded from memory plus a 2026-10-14 deal check, so it's thinner on private and non-US vendors and on `ai_security` (no primary vendor yet). Treat broad-query hits outside the graph as a chance to widen coverage.
- **Deal statuses as of seeding:** Google–Wiz and PANW–CyberArk are closed. ServiceNow–Armis and Accenture–Dragos are `reported` and need verifying. Cloudflare→GlobalSign root purchase and Cloudflare's public CA were announced 2026-09-29 and aren't issuing yet. That's the first event node. IonQ–Elisity (~$1.3B all-stock) is `announced` with no exact date, and IonQ–ID Quantique is `reported` (from memory). Verify both.
- **PQC facts as of seeding (vendor blogs, not checked on nist.gov):** FIPS 203/204/205 are final (Aug 2024). FIPS 206 and HQC are still pending. NIST IR 8547 sets 2030 deprecation and 2035 disallowance. CNSA 2.0 requires PQC in new national-security systems from 2027.
- `concepts.mmd` is the concept-graph snapshot (`mermaid --concepts --events-days 365`).
- `landscape.mmd` is a `--primary-only` mermaid snapshot. Regenerate it after any significant edit to `companies[]`.
