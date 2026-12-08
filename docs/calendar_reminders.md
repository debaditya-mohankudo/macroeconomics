# Calendar and reminders

Moved verbatim from `CLAUDE.md` (task:667e773d) so it is read on demand, not loaded every session.

## Calendar and reminders go through the `mac` CLI

Calendar.app and Apple Reminders are reached through the `mac` CLI in Bash
(JSON on stdout; a failure prints `{"error": {...}}` and exits non-zero). If
you are unsure of a verb, `mcp__find_cli__find_cli` with a plain-words task
("create a reminder") returns it, and `mac <area> <verb> --help` gives its
arguments.

## Dated catalysts go on the calendar

When a `/stock-tracker` run surfaces a dated future catalyst worth checking
on a specific day — NCD redemption, postal-ballot/AGM result, scheme/NCLT
hearing date, earnings date, lock-in expiry, etc. — add it to the user's
`market-watch` calendar, not just as text in the config's `next_watch` /
the checkpoint's `watch_items`:

    mac calendar add_event --calendar market-watch --notes "..." TITLE START

Always pass `--calendar market-watch`: the default `Work` calendar does not
exist on this Mac. `market-watch` is a local calendar (created on this Mac,
not iCloud-synced), ID `333ADFD2-5621-4254-95EA-8D3EC63FFEE0`. `--calendar`
matches either the name or the ID, so if a call fails with "Calendar not
found: market-watch", retry with the ID. Do this proactively as part of the
run (Step 7), not only when asked; if the date moves, replace the event
(`mac calendar delete_event --calendar market-watch TITLE`, then
`add_event`) rather than leaving a stale one. `next_watch` text only
surfaces if the user re-reads the config; a calendar event surfaces on its
own on the right date.

## Timed action items go to Apple Reminders, not the calendar

The `market-watch` calendar is for market events (data prints, expiries,
policy decisions, earnings, corporate-action dates). A to-do with a due
time -- "pull participant OI after 19:00", "re-capture the chain at 15:00",
"run `fii_dii refresh` after 18:00" -- goes into Apple Reminders instead,
list `market-watch-reminders`, so it doesn't crowd the calendar:

    mac reminders create --list market-watch-reminders \
        --due-date YYYY-MM-DDTHH:MM:SS --notes "..." TITLE

`--due-date` is full ISO, local time; a space-separated datetime errors. A
reminder can be ticked off; a calendar event can't. Put the command to run
and the baseline it's judged against in the notes. When the date or
baseline moves, edit the reminder in place with
`mac reminders update ID [--title] [--due-date] [--notes]` (ids are
`x-apple-reminder://...` from `mac reminders list`) rather than leaving a
stale one -- a due date can be moved but not cleared. `mac reminders list`
returns "No reminders found." for both an empty and a missing list;
`mac reminders lists` gives list names with open counts.

## Read the 7-day calendar for ambient context

Before market analysis, a `/stock-tracker` run, or a graph `watch_next`
refresh, list the `market-watch` events for today through the next 7 days:

    mac calendar list_events --calendar market-watch TODAY TODAY+7

(`mac calendar get_events_by_date DATE` covers a single day.) Events such
as US data prints (NFP/ADP/CPI), NSE holidays and F&O expiry, a
bellwether's earnings, or a policy decision are the ambient backdrop for a
day's price and flow moves. Check them before reading a move as
stock-specific. The listing shows titles only; `--full` adds the notes,
which often name the graph node an event keys off.

## Delete reminders more than 48 hours old

Every graph run deletes each `market-watch-reminders` item whose `dueDate` is
more than 48 hours past (`mac reminders delete ID`), whether or not it was
scored. A test that is still open moves to that graph's `watch_next` `flags`,
or to a new reminder with a future date. Undated reminders are left alone.

## Read the next month of reminders too

At the same points, also read the open `market-watch-reminders` items due
from today through today + 30 days, plus any overdue ones still open, via
`mac reminders list --list market-watch-reminders`. It has no date filter,
so filter on `dueDate` yourself. Reminders hold the pending checks:
weekly-close tests for a thesis tier, a falsifier threshold, a data pull
with its baseline. A month covers the open checks that span more than a
week. Before analysing a stock, sector or graph, see whether a reminder
already names it. If it does, judge the move against that reminder's
baseline. If the analysis settles a reminder's question, tick it with
`mac reminders complete ID`. If it shifts the baseline or the date, edit
the reminder with `mac reminders update ID ...`.

