# Graph vault notes

One row per graph: where its run report goes and its layout. A run reads only
its own row: `awk -F'|' '$2 ~ /<name>/' docs/graph_vault_notes.md`.

| graph | vault note |
|---|---|
| fii-flows / index-inflows | `Market/Flows & Regime/FII-DII Flows/FII-DII Report_<YYYY-MM-DD>.md` (a dated report, one note per day, with `tags: [market, fii-dii, flows, report]`; no archive/index note and no `FII-DII Run_` note -- find a day's notes with `mac vault_log recent --kind created`) |
| india-market-open-signal | `Market/Flows & Regime/India Open Signal/India Open Signal_<YYYY-MM-DD>.md` (one note per day; passes append as `##` sections; the old `run logs archive.md` is now only an index) |
| kospi-open-signal | `Market/Flows & Regime/Kospi Open Signal/Kospi Open Signal_<YYYY-MM-DD>.md` (one note per day; passes append as `##` sections) |
| us-market-open-signal | `Market/Flows & Regime/US Open Signal/US Open Signal run <YYYY-MM-DD> premarket.md` (one note per day; passes append as `##` sections; the old `run logs archive.md` is no longer appended to) |
| risk-regime / phase map | `Market/Flows & Regime/Risk Regime/Risk Regime Report_<YYYY-MM-DD>.md` (a dated report, one note per run, with `tags: [market, risk-regime, report]` and `watch_next_row` in the frontmatter; sections Verdict, Tiers, Flows, Sectors, Crowding, Falsifiers, How to apply; the old `run logs archive.md` is no longer appended to) |
| fed-rate-hike-signal | `Market/Macro/Fed Rate Hike Odds run <YYYY-MM-DD> <session>.md` (a dated note, one per run, with `tags: [market, macro, fed, rate-hike, report]` and `date`; sections Odds by venue, Scored, Not found, Next, How to apply; the old `run logs archive.md` is no longer appended to) |
| dxy-rise-signal | `Market/Macro/DXY_OUTLOOK_<YYYY-MM-DD>.md` (one note per day; passes append as `##` sections) |
| weekly-india-signal | `Market/weekly-india-signal/<Mon date> to <Fri date> India Weekly Signal.md` (one note per run) |
| ai-capex cycle / bubble | `Market/Themes/AI Capex Report_<YYYY-MM-DD>.md` (a dated report, one note per run, with `tags: [market, ai-capex, themes, report]` and `watch_next_row` in the frontmatter; sections Verdict, Numbers, What moved it, Falsifiers and next, Gaps, How to apply; a second run the same day takes `_2`; write it with `mac vault write`, never append; the old `run logs archive.md` is no longer appended to) |
| private-credit-stress | `Market/Themes/Private Credit Report_<YYYY-MM-DD>.md` (a dated report, one note per run, with `tags: [market, private-credit, themes, report]` and `watch_next_row` in the frontmatter; sections Verdict, Numbers, What moved it, Falsifiers and next, Gaps, How to apply; a second run the same day takes `_2`; write it with `mac vault write`, never append) |
| gold-price-action | `Market/Commodities/GOLD_PRICE_ACTION_GRAPH_RUN_<YYYY-MM-DD>.md` (one note per day, with `tags: [market, gold, report]`, `date` and `watch_next_row`; sections Read, What moved it, Gaps, Next, How to apply; later passes append `##` sections) |
| us-macro | `Market/Macro/US Macro Report_<YYYY-MM-DD>.md` (a dated report, one note per run, with `tags: [market, macro, us-macro, report]` and `watch_next_row` in the frontmatter; sections Verdict, What moved, Gaps, Calendar, How to apply, Sources; What moved always gives the dollar index (DXY) its own row, with level and change; the old `run logs archive.md` is no longer appended to) |
| india-macro | `Market/Macro/India Macro Report_<YYYY-MM-DD>.md` (a dated report, one note per run, with `tags: [market, macro, india, report]` and `watch_next_row` in the frontmatter; sections Verdict, What moved, Gaps, Calendar, How to apply, Sources; the old `run logs archive.md` is no longer appended to) |
| silver-price-action | `Market/Commodities/SILVER_PRICE_ACTION_GRAPH_RUN_<YYYY-MM-DD>.md` (one note per day, with `tags: [market, silver, report]`, `date` and `watch_next_row`; sections Read, Supply and demand, Cross-asset, Gaps, Next, How to apply; later passes append `##` sections) |
