# Graph-runs review — 2026-12-06

Scope: the runbook (`docs/graph_run_card.md`), `docs/graph_run_protocol.md`,
`docs/graph_vault_notes.md`, five of the run skills, and the injected
pre-flight (`scripts/graph_preflight.sh`). The pre-flight was timed and the
Bash audit pulled for about 45 graph runs since 2026-12-04. Work tracked in
task:eeaa743d.

**Overall:** the structure is sound. Each run starts from the prior
`watch_next` row and works out what changed, and recent runs finish in 3–5
minutes with 8–20 shell calls. The problems are in two places: the runbook
never says what a run is for, and the pre-flight brings in a lot of noise and
drift.

## 1. Does it show what each skill is for?

Partly. The goal shows clearly in the skill descriptions, and some skills lead
with a sharp framing (ai-capex: "a fragile base with no trigger reads as a
bubble, not a burst"; gold: "First question: which regime broke it"). The gaps:

- **The runbook is only mechanics.** Its five sections are: already run today,
  pre-flight, sourcing, write, close out. Nothing says "the run tests the last
  call: score the prior row's falsifier first, then re-answer the graph's
  question". Only the gold skill asks for this ("Resolve the prior row's
  falsifier explicitly").

- **Each graph's own reading guide is mostly ignored.** All 13 living graphs
  carry `meta.how_to_read` (weekly-india calls it `meta.terminal`). Only 6
  skills point to it, and the pre-flight doesn't print it. Gold, silver,
  ai-capex, kospi, us-open and weekly-india never read their own convention.

- **The India-open skill hides its goal.** 224 lines, mostly fixes added after
  past misses (gap arithmetic, the Kospi lean, the Taiwan table, results,
  USD/INR, scheduling the 09:09 read). The question it answers — "where does
  the Nifty open, and with what range" — has to be pieced together. The Kospi
  and Taiwan sections both end in the same rule ("a lean on the range, never a
  gap term"), stated twice.

- **"How to apply" is written for the next run, not for the reader.** Only the
  four skills with a plain-language dashboard (gold, ai-capex, dxy, fed) turn
  the read into an actionable view.

## 2. Does it run efficiently?

Mostly yes. Where it wastes effort:

| Issue | Evidence | Cost |
|---|---|---|
| Only 5 of 12 graph skills inject the pre-flight | ai-capex, india-open, kospi, us-open, fii-dii, index-inflows and india-risk run it by hand: about 6 calls before any real work (runs ed605b9d, 96ab83c3) | Time and calls on every run; India-open is the time-critical one |
| Pre-flight output is about 40% noise | Gold: 15.8 KB (~4k tokens) in 4.6 s | Tokens on every run |
| ↳ Memory search on `"<stem> graph"` | 20 hits, most unrelated (thangamayil, siemens, UPI MDR, jensen) | |
| ↳ Plug status sends the run to stale owners | Gold's plugs are owned by `equity-drawdown-classifier` (last run 10-08) and `gold-price-domain` (10-31); no skill refreshes them, so "read plug owners before the web" pulls two-month-old reads, and gold already loads COT itself | Wasted reads, risk of using a stale read |
| ↳ Reminders dumped as raw JSON | All 9 reminders (LTTS, boschltd…), not filtered by graph | |
| ↳ Freshness lists metrics no longer updated | CFTC T-bond metrics stuck at 09-29 show as stale every run | |
| Help lookups mid-run | `mac vault --help`, `mac vault write --help`, `graph_metrics series --help` recur (07d2346b, 96ab83c3) because the runbook says `/vault-save` while runs use `mac vault write` | 1–3 calls per run |
| The prior row is read 3–6 times per run | `show --brief`, a full `show` to scratch, grep, then `put` | Small, but repeats |

## 3. Docs that contradict each other

- **Three ways to write the vault note.** The runbook says `/vault-save`,
  `skills/weekly-india-signal/SKILL.md:111` says `obsidian vault=Documents
  create`, and runs actually use `mac vault write`.

- **The protocol still says to append to the archive note.**
  `docs/graph_run_protocol.md:298` gives that as the raw command, but
  `graph_vault_notes.md` says the archives are no longer appended to.

- **The protocol's graph table is out of date.** It says "ten living graphs"
  and is missing gold-price-action and silver-price-action.

- **The pre-flight scripts use system `python3`.** That breaks the project's
  uv-only rule; it works only because the scripts use nothing outside the
  standard library.

## Recommendations

| # | Recommendation | Status |
|---|---|---|
| 1 | Add a "Question" step to the runbook: state the terminal node's question, print `meta.how_to_read`, score the prior row's falsifier before any sourcing. | **Done**: card §0.5 (score into `flags.prior_call_scored`); the pre-flight prints each graph's goal/frame, terminal and `how_to_read` (weekly-india: `checks`), values clipped at 400 chars. |
| 2 | Inject the pre-flight into the remaining 7 skills, India-open first. | **Done**: all 12 graph skills inject it. `graph_preflight.sh` now takes `stem[,stem2]` for the two-graph skills (ai-capex, fii-dii, india-risk) and a topic regex. us-open's hand-run vault-log block removed. |
| 3 | Cut the pre-flight's noise. | **Done**: memory hits filtered to slugs matching the skill's topic regex (body-only hits counted, not listed); plug status `--dead-after-days 21 --brief` (DEAD owners one line, at most 3 mentions of 240 chars per node); reminders filtered to the topic and 30 days, other graphs shown only when >48h overdue (marked DELETE); freshness one line per node; new `retired` cadence, set on the 9 CFTC Treasury series and 7 expired GIFT/VIX contract snapshots; `--brief` keeps only the newest 2 dates of date-stamped list items. Formatters run under `uv run` (`scripts/preflight_fmt.py`), no system `python3`. Gold: 15.8 KB to 10.6 KB. |
| 4 | Fix the stale owners behind gold's plugs: move ownership to graphs still refreshed, or drop the plugs (graph change, own commit). | **Done differently** (task:563de9b3): the premise was half wrong. `comex_futures_positioning`'s owner watch_next is dead, but `load-cot` writes its series weekly into the store under `gold-price-domain.json`, and the gold run reads it there; dropping the plug would cut that link. Plug status now lists each node of a DEAD owner with its live store series (`mac graph_metrics get <node>`) or "source it yourself" (`gold_etf_flows`, `forced_deleveraging`). No graph changed. Follow-up: `equity-drawdown-classifier` and `gold-price-domain` own plugs imported by 6 graphs and no skill refreshes either; refresh them, or retire them as owners, as one cross-graph decision. |
| 5 | One vault write command: the exact `mac vault write` call in the runbook; fix weekly-india and protocol §5.4. | **Done**: card §4 step 4 gives `mac vault write` / `mac vault append`; weekly-india and protocol §5.4 point at it; protocol table now lists twelve skills including gold and silver. |
| 6 | Shorten India-open: merge the Kospi and Taiwan sections under one "range leans" heading. | **Done** (task:18e67bc9): one "Range leans: Kospi and Taiwan" section states the timing and the "lean on the range, never a gap term" rule once, with Kospi and Taiwan as subsections; the opening paragraph now states the question (where Nifty cash opens, in what range) and how the central level is built. No fact dropped. |
| 7 | **New:** prune the ai-capex rows. `ai-capex-cycle` carries 88 `flags` and 56 `would_flip_to_plateau_or_drawdown` entries, `ai-capex-bubble` 77 / 55 / 39, roughly half of them date-stamped day logs, against card §3 ("no per-day history"). Even after the dated trim each `--brief` row is ~20 KB, so its pre-flight is ~50 KB. The next run should rewrite the lists to open tests only. | **Done** (task:d14038fe): rows 775/776 rewrite every list to open tests keyed by node (cycle flags 88→14, would_flip 56→13, supports 39→6; bubble flags 77→11, would_confirm 55→14, would_refute 39→6) and keep the newest 2 dated `net_read.events`; regime, node reads, tile and plain unchanged. `--brief` ~20 KB → ~12 KB per row (the rest is `net_read`). Cause fixed in card §3: the no-per-day-history rule named only `flags`, so runs prepended dated entries to the `would_*`/`supports_*` lists; it now covers every list. |
| 8 | **New:** `risk-regime-tier-allocation`'s `--brief` row is 27 KB; same check as #7. | **Done** (task:6f784ae7): row 777 rewrites `flags` to open tests and standing caveats keyed by node (63 → 21 keys, 19.6 KB → 4.6 KB); about 40 dropped keys were day logs (`run_2026_10_10`, `falsifier_ticks_…`, `etf_nav_11_06`) whose still-open parts moved under their node; regime, `net_read`, falsifier lists, screens and tile unchanged. `--brief` 27 KB → 16.7 KB; the rest is `net_read` (66 node headlines, ~10.7 KB), which is the design. Cause: `brief()` dated a dict key only when it began with `YYYY-MM-DD`, so the underscore spelling runs used for flags was never trimmed; it now matches a full date anywhere in the key, sorted by that date (test added). Side effect: fii-flows' `regime.pass_2026-12-0x` pass logs now trim to the newest 2 in the brief. |
