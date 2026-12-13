"""Append-only SQLite store for the living graphs' `watch_next` sections.

The graph JSON files own the stable graph (nodes, edges, meta). `watch_next`
is the one section every run overwrites, so it lives here instead: a refresh
is `put`, the graph file is not touched, and nothing needs a git commit.

Contract
  * `put` only ever INSERTs. History is every row for a graph, newest last, so
    "diff against the last run" is `history(graph, 2)`.
  * A graph is keyed by its file basename (unique across ontology/ and
    stock_knowledge_graphs/ -- external_plug already resolves owners by name).
  * `read` never returns an empty dict for a graph it does not know. A missing
    DB, a graph with no row, or a DB older than a watch_next still sitting in
    the JSON raises WatchNextError. A graph that genuinely has no watch_next
    has a row whose body is `{}` (written by `import`).
  * `prune` is the one deleter: it drops rows recorded more than N days ago
    (default 90) but always keeps each graph's newest KEEP_NEWEST rows, so
    `read` and `history --diff` keep working. Dry run unless `--apply`, which
    backs the DB up first.
  * `strip` removes the key from the JSON by text splice, and only after the DB
    holds an identical copy -- so the key cannot be dropped without a home.

CLI: python -m stock_tracker.utils.watch_next_store {put,show [--brief],history,status,import,strip,backup,prune}
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date as _date
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from stock_tracker.utils import home

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
GRAPH_DIRS = [REPO_ROOT / "ontology", REPO_ROOT / "stock_knowledge_graphs"]
DEFAULT_DB = Path(home.data_path("watch_next.db")).expanduser()
BACKUP_DIR = (home.home() / "backup" if home.home()
              else Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "Databases")
BACKUP_NAME = "watch_next_backup.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS watch_next (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    graph       TEXT NOT NULL,
    updated     TEXT,
    recorded_at TEXT NOT NULL,
    body        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_watch_next_graph ON watch_next(graph, id);
"""


class WatchNextError(RuntimeError):
    """The DB cannot answer a read truthfully (missing, no row, or stale)."""


class NoRowError(WatchNextError):
    """The DB is fine but has no row for this graph."""


def db_path() -> Path:
    return Path(os.environ.get("WATCH_NEXT_DB") or DEFAULT_DB)


def graph_name(graph: str | Path) -> str:
    """The store key: the graph file's basename. A bare slug gets `.json` appended, but only
    if that graph file exists, so a typo is an error rather than a silent miss."""
    name = Path(graph).name
    if name.endswith(".json"):
        return name
    if resolve_graph(f"{name}.json") is None:
        raise WatchNextError(
            f"no graph file {name}.json under {', '.join(str(d) for d in GRAPH_DIRS)}. "
            f"Pass the graph file name (e.g. {name}-domain.json)."
        )
    return f"{name}.json"


def graph_files() -> list[Path]:
    files: list[Path] = []
    for d in GRAPH_DIRS:
        if d.exists():
            files.extend(sorted(d.glob("*.json")))
    return [f for f in files if f.name != "taxonomy.json"]


def resolve_graph(graph: str | Path) -> Path | None:
    p = Path(graph)
    if p.exists():
        return p
    for d in GRAPH_DIRS:
        if (d / p.name).exists():
            return d / p.name
    return None


def _connect(create: bool = False) -> sqlite3.Connection:
    path = db_path()
    if not create and not path.exists():
        raise WatchNextError(
            f"watch_next DB not found at {path}. Restore it from {BACKUP_DIR / BACKUP_NAME} "
            f"(`python -m stock_tracker.utils.watch_next_store restore`) or rebuild with `import`."
        )
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def _json_watch_next(graph: str | Path) -> dict | None:
    """The watch_next still sitting in the graph JSON, or None if the key is gone."""
    p = resolve_graph(graph)
    if p is None:
        return None
    wn = json.loads(p.read_text(encoding="utf-8")).get("watch_next")
    return wn if isinstance(wn, dict) else None


def put(graph: str | Path, body: dict, *, backup: bool = True) -> int:
    if not isinstance(body, dict):
        raise ValueError("watch_next must be a JSON object")
    con = _connect(create=True)
    with con:
        cur = con.execute(
            "INSERT INTO watch_next(graph, updated, recorded_at, body) VALUES (?,?,?,?)",
            (graph_name(graph), body.get("updated"),
             datetime.now(timezone.utc).isoformat(timespec="seconds"),
             json.dumps(body, ensure_ascii=False)),
        )
    con.close()
    if backup:
        try:
            make_backup()
        except OSError as e:
            print(f"warning: backup failed: {e}", file=sys.stderr)
    return cur.lastrowid


def history(graph: str | Path, n: int = 5) -> list[dict]:
    """Newest-first list of {id, updated, recorded_at, body}; raises if the graph has no row."""
    name = graph_name(graph)
    con = _connect()
    rows = con.execute(
        "SELECT id, updated, recorded_at, body FROM watch_next WHERE graph=? ORDER BY id DESC LIMIT ?",
        (name, n)).fetchall()
    con.close()
    if not rows:
        raise NoRowError(
            f"no watch_next row for {name} in {db_path()}. New graph? Record one with "
            f"`python -m stock_tracker.utils.watch_next_store put {name} <file.json>` "
            f"(use `{{}}` if it has none)."
        )
    return [{"id": i, "updated": u, "recorded_at": r, "body": json.loads(b)} for i, u, r, b in rows]


def read(graph: str | Path) -> dict:
    """Latest watch_next for a graph. Never an unexplained empty dict."""
    name = graph_name(graph)
    latest = history(name, 1)[0]
    leftover = _json_watch_next(name)
    if leftover and (leftover.get("updated") or "") > (latest["updated"] or ""):
        raise WatchNextError(
            f"DB is stale for {name}: latest row is {latest['updated']}, but the JSON file "
            f"still carries watch_next dated {leftover['updated']}. Run `import` (or restore a newer DB)."
        )
    return latest["body"]


BRIEF_KEYS = {"updated", "as_of", "session", "vault", "regime", "net_read", "current_reads",
              "triggers", "flags", "prior_session_outcome", "gaps"}
BRIEF_STR = 240     # max chars per string
BRIEF_DATES = 2     # newest date-keyed entries kept per dict
BRIEF_NODE = 120    # max chars per node reading under net_read/current_reads.nodes
# a dict key carrying a full date anywhere: "2026-10-21", "event_2026-10-21",
# "2026-10-21_data", and the underscore spelling runs used for flags
# ("run_2026_10_10", "falsifier_ticks_2026_10_13", "run_gaps_2026_11_25")
_DATE_KEY = re.compile(r"(?<!\d)(\d{4})[-_](\d{2})[-_](\d{2})(?!\d)")
# a list item stamped "[12-06 ...]" or "[2026-12-06]": a per-day log line, not an open test
_DATED_ITEM = re.compile(r"^\[(\d{4}-)?(\d{2})-(\d{2})")


def _item_date(x) -> str | None:
    """ISO date of a stamped list item; a bare MM-DD takes the year that puts it
    on or before today (so a January run sorts "[12-30]" before "[01-02]")."""
    m = isinstance(x, str) and _DATED_ITEM.match(x)
    if not m:
        return None
    today = _date.today()
    year = int(m[1][:4]) if m[1] else today.year
    try:
        d = _date(year, int(m[2]), int(m[3]))
    except ValueError:
        return None
    if not m[1] and d > today:
        d = d.replace(year=year - 1) if not (d.month == 2 and d.day == 29) else _date(year - 1, 2, 28)
    return d.isoformat()


def _keep_top(k: str) -> bool:
    return k in BRIEF_KEYS or k.startswith("would_")


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + "…"


def _headline(v) -> str:
    if isinstance(v, dict) and isinstance(v.get("read"), str):
        v = v["read"]
    return _clip(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), BRIEF_NODE)


def brief(body: dict) -> dict:
    """A compact view of a watch_next body for a run's pre-flight: the current
    read, open tests and flags, without the per-day history bodies accumulate.

    Derived on read, never stored. List items (flags, triggers) are all kept,
    only clipped. Every key or dated entry it leaves out is counted under
    `_omitted`, so a reader knows to `show` the full body when it needs one.
    """
    omitted: dict[str, object] = {}

    def compact(v, path: str):
        if isinstance(v, str):
            return _clip(v, BRIEF_STR)
        if isinstance(v, list):
            # Undated items (open tests) are all kept, clipped. Date-stamped items are
            # per-day history: keep the newest BRIEF_DATES dates, like dated dict keys.
            stamp = [_item_date(x) for x in v]
            keep = set(sorted({d for d in stamp if d}, reverse=True)[:BRIEF_DATES])
            dropped = sum(1 for d in stamp if d and d not in keep)
            if dropped:
                omitted[path] = f"{dropped} older dated items"
            return [compact(x, f"{path}[{i}]") for i, (x, d) in enumerate(zip(v, stamp)) if not d or d in keep]
        if isinstance(v, dict) and path.endswith(".nodes"):
            # A run re-reads every node anyway; the prior row only needs each one's headline.
            return {k: _headline(x) for k, x in v.items()}
        if isinstance(v, dict):
            stamp = {k: "-".join(m.groups()) for k in v if (m := _DATE_KEY.search(k))}
            dated = sorted(stamp, key=lambda k: (stamp[k], k), reverse=True)
            drop = set(dated[BRIEF_DATES:])
            if drop:
                days = sorted(stamp[k] for k in drop)
                omitted[path] = f"{len(drop)} older dated entries ({days[0]}..{days[-1]})"
            return {k: compact(x, f"{path}.{k}") for k, x in v.items() if k not in drop}
        return v

    out = {k: compact(v, k) for k, v in body.items() if _keep_top(k)}
    rest = sorted(k for k in body if not _keep_top(k))
    if rest:
        omitted["keys"] = rest
    if omitted:
        out["_omitted"] = omitted
    return out


KEEP_NEWEST = 2


def prune(days: int = 90, *, apply: bool = False, now: datetime | None = None) -> tuple[int, int]:
    """Delete rows older than `days`, sparing each graph's newest KEEP_NEWEST rows.

    Returns (rows_matched, bytes_matched). With apply=False nothing is deleted.
    """
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat(timespec="seconds")
    con = _connect()
    ids = [i for (i,) in con.execute(
        """SELECT id FROM (
               SELECT id, recorded_at,
                      ROW_NUMBER() OVER (PARTITION BY graph ORDER BY id DESC) AS rn
               FROM watch_next)
           WHERE rn > ? AND recorded_at < ?""", (KEEP_NEWEST, cutoff))]
    size = 0
    if ids:
        q = ",".join("?" * len(ids))
        size = con.execute(f"SELECT COALESCE(SUM(LENGTH(body)),0) FROM watch_next WHERE id IN ({q})", ids).fetchone()[0]
    if apply and ids:
        make_backup()
        with con:
            con.execute(f"DELETE FROM watch_next WHERE id IN ({q})", ids)
        con.execute("VACUUM")
    con.close()
    return len(ids), size


def make_backup(dest: Path | None = None) -> Path:
    dest = dest or (BACKUP_DIR / BACKUP_NAME)
    if not dest.parent.exists():
        raise OSError(f"backup directory missing: {dest.parent}")
    src = _connect()
    out = sqlite3.connect(dest)
    with out:
        src.backup(out)
    out.close()
    src.close()
    return dest


def restore(src: Path | None = None) -> Path:
    src = src or (BACKUP_DIR / BACKUP_NAME)
    if not src.exists():
        raise WatchNextError(f"backup not found: {src}")
    if db_path().exists():
        raise WatchNextError(f"{db_path()} exists; move it aside before restoring")
    db_path().parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(src)
    d = sqlite3.connect(db_path())
    with d:
        s.backup(d)
    s.close(); d.close()
    return db_path()


# --- one-time migration -----------------------------------------------------

def import_all() -> tuple[int, int]:
    """Record each graph's JSON watch_next (or {}) unless the DB already has that exact body.
    Returns (rows written, rows skipped)."""
    wrote = skipped = 0
    for f in graph_files():
        body = _json_watch_next(f) or {}
        try:
            current = history(f, 1)[0]["body"]
        except WatchNextError:
            current = None
        if current == body:
            skipped += 1
            continue
        if current is not None and not body:
            skipped += 1  # key already stripped; the DB is the source of truth
            continue
        put(f, body, backup=False)
        wrote += 1
    try:
        make_backup()
    except OSError as e:
        print(f"warning: backup failed: {e}", file=sys.stderr)
    return wrote, skipped


def _splice_out_key(text: str, key: str) -> str:
    """Remove a top-level `"key": {...}` member by text, leaving the rest byte-identical."""
    m = re.search(rf'\n[ \t]*"{key}":', text)  # indent varies (1 or 2 spaces) across files
    if m is None:
        return text
    start = m.start()
    val_start = text.index("{", start)
    _, val_end = json.JSONDecoder().raw_decode(text, val_start)
    end = val_end
    if text[end:end + 1] == ",":
        end += 1
        # swallow the blank line that separated this block from the next member
        while text[end:end + 2] == "\n\n":
            end += 1
        return text[:start] + text[end:]
    # last member: drop the comma that preceded it instead
    head = text[:start].rstrip()
    if head.endswith(","):
        head = head[:-1]
    return head + text[end:]


def strip_all() -> list[str]:
    """Drop watch_next from every graph JSON whose DB copy is identical. Refuses otherwise."""
    done = []
    for f in graph_files():
        body = _json_watch_next(f)
        if body is None:
            continue
        if history(f, 1)[0]["body"] != body:
            raise WatchNextError(f"{f.name}: DB copy differs from the JSON; run `import` first")
        text = f.read_text(encoding="utf-8")
        new = _splice_out_key(text, "watch_next")
        before, after = json.loads(text), json.loads(new)
        before.pop("watch_next")
        if before != after:
            raise WatchNextError(f"{f.name}: splice changed more than watch_next; file left untouched")
        f.write_text(new, encoding="utf-8")
        done.append(f.name)
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("put", help="record a new watch_next for GRAPH from a JSON file ('-' = stdin)")
    p.add_argument("graph"); p.add_argument("file")
    s = sub.add_parser("show", help="print the latest watch_next (--brief: current read, open tests and flags only)")
    s.add_argument("graph"); s.add_argument("--brief", action="store_true")
    h = sub.add_parser("history", help="list recent runs (newest first); --diff prints the last two bodies' changed top-level keys")
    h.add_argument("graph"); h.add_argument("-n", type=int, default=5); h.add_argument("--diff", action="store_true")
    sub.add_parser("status", help="latest updated date per graph")
    sub.add_parser("import", help="one-time: load every graph's JSON watch_next into the DB")
    sub.add_parser("strip", help="one-time: drop watch_next from graph JSON (only where the DB holds an identical copy)")
    sub.add_parser("backup", help=f"copy the DB to {BACKUP_DIR / BACKUP_NAME}")
    pr = sub.add_parser("prune", help="delete rows older than --days (default 90), keeping each graph's newest 2; dry run unless --apply")
    pr.add_argument("--days", type=int, default=90); pr.add_argument("--apply", action="store_true")
    sub.add_parser("restore", help="rebuild a missing DB from the backup")
    a = ap.parse_args()
    try:
        if a.cmd == "put":
            raw = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
            print(f"recorded row {put(a.graph, json.loads(raw))} for {graph_name(a.graph)}")
        elif a.cmd == "show":
            body = read(a.graph)
            print(json.dumps(brief(body) if a.brief else body, indent=2, ensure_ascii=False))
        elif a.cmd == "history":
            rows = history(a.graph, 2 if a.diff else a.n)
            if a.diff:
                if len(rows) < 2:
                    print("only one run recorded")
                else:
                    new, old = rows[0]["body"], rows[1]["body"]
                    for k in sorted(set(new) | set(old)):
                        if new.get(k) != old.get(k):
                            print(f"--- {k}\n  was: {json.dumps(old.get(k), ensure_ascii=False)[:600]}\n  now: {json.dumps(new.get(k), ensure_ascii=False)[:600]}")
            else:
                for r in rows:
                    print(f"{r['id']:>6}  updated={r['updated']}  recorded={r['recorded_at']}  keys={len(r['body'])}")
        elif a.cmd == "status":
            for f in graph_files():
                r = history(f, 1)[0]
                print(f"{r['updated'] or '-':<12} {f.name}")
        elif a.cmd == "import":
            print("wrote %d, skipped %d" % import_all())
        elif a.cmd == "strip":
            done = strip_all()
            print(f"stripped watch_next from {len(done)} files")
        elif a.cmd == "backup":
            print(make_backup())
        elif a.cmd == "prune":
            n, size = prune(a.days, apply=a.apply)
            print(f"{'deleted' if a.apply else 'would delete'} {n} rows ({size} body bytes) older than {a.days} days")
        elif a.cmd == "restore":
            print(restore())
    except WatchNextError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
