"""Append-only SQLite store for each tracked stock's `live` block.

The `live` block is the run-to-run snapshot every /stock-tracker run overwrites
wholesale, the same shape of problem as a graph's `watch_next`. It lives in the
same DB (so the same iCloud backup covers it) in its own `live` table; a refresh
is `put`, and the stock's config JSON is not touched.

Contract (mirrors watch_next_store)
  * `put` only ever INSERTs; history is every row for a slug, newest last.
  * A stock is keyed by its config slug (file basename without `.json`).
  * `read` never returns an empty dict for a slug it does not know. A missing DB,
    a slug with no row, or a DB older than a `live` still sitting in the config
    raises LiveStoreError. A config that genuinely has no live block has a row
    whose body is `{}` (written by `import`).
  * `strip` removes the key from the config by text splice, and only after the DB
    holds an identical copy.

CLI: python -m stock_tracker.utils.live_store {put,show,history,status,import,strip}
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from stock_tracker.utils import home
from stock_tracker.utils import watch_next_store as wns

CONFIG_DIR = home.config_dir()

SCHEMA = """
CREATE TABLE IF NOT EXISTS live (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT NOT NULL,
    as_of       TEXT,
    recorded_at TEXT NOT NULL,
    body        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_live_slug ON live(slug, id);
"""


class LiveStoreError(RuntimeError):
    """The DB cannot answer a read truthfully (missing, no row, or stale)."""


def config_files() -> list[Path]:
    return sorted(CONFIG_DIR.glob("*.json"))


def slug_of(slug: str | Path) -> str:
    name = Path(slug).name
    return name[:-5] if name.endswith(".json") else name


def _connect(create: bool = False) -> sqlite3.Connection:
    path = wns.db_path()
    if not create and not path.exists():
        raise LiveStoreError(
            f"DB not found at {path}. Restore it with "
            f"`python -m stock_tracker.utils.watch_next_store restore`."
        )
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def _json_live(slug: str) -> dict | None:
    """The live block still sitting in the config JSON, or None if the key is gone."""
    p = CONFIG_DIR / f"{slug_of(slug)}.json"
    if not p.exists():
        return None
    live = json.loads(p.read_text(encoding="utf-8")).get("live")
    return live if isinstance(live, dict) else None


def put(slug: str | Path, body: dict, *, backup: bool = True) -> int:
    if not isinstance(body, dict):
        raise ValueError("live must be a JSON object")
    name = slug_of(slug)
    if not (CONFIG_DIR / f"{name}.json").exists():
        raise LiveStoreError(f"no config {name}.json under {CONFIG_DIR}")
    con = _connect(create=True)
    with con:
        cur = con.execute(
            "INSERT INTO live(slug, as_of, recorded_at, body) VALUES (?,?,?,?)",
            (name, body.get("as_of"),
             datetime.now(timezone.utc).isoformat(timespec="seconds"),
             json.dumps(body, ensure_ascii=False)),
        )
    con.close()
    if backup:
        try:
            wns.make_backup()
        except OSError as e:
            print(f"warning: backup failed: {e}", file=sys.stderr)
    return cur.lastrowid


def history(slug: str | Path, n: int = 5) -> list[dict]:
    """Newest-first list of {id, as_of, recorded_at, body}; raises if the slug has no row."""
    name = slug_of(slug)
    # A new home has no DB and no backup to restore; that is just "no row yet".
    con = _connect(create=home.home() is not None)
    rows = con.execute(
        "SELECT id, as_of, recorded_at, body FROM live WHERE slug=? ORDER BY id DESC LIMIT ?",
        (name, n)).fetchall()
    con.close()
    if not rows:
        raise LiveStoreError(
            f"no live row for {name} in {wns.db_path()}. Record one with "
            f"`python -m stock_tracker.utils.live_store put {name} <file.json>`."
        )
    return [{"id": i, "as_of": a, "recorded_at": r, "body": json.loads(b)} for i, a, r, b in rows]


def read(slug: str | Path) -> dict:
    """Latest live block for a stock. Never an unexplained empty dict."""
    name = slug_of(slug)
    latest = history(name, 1)[0]
    leftover = _json_live(name)
    if leftover and (leftover.get("as_of") or "") > (latest["as_of"] or ""):
        raise LiveStoreError(
            f"DB is stale for {name}: latest row is {latest['as_of']}, but the config "
            f"still carries live dated {leftover['as_of']}. Run `import`."
        )
    return latest["body"]


def import_all() -> tuple[int, int]:
    """Record each config's JSON live block (or {}) unless the DB already holds that exact body.
    Returns (rows written, rows skipped)."""
    wrote = skipped = 0
    for f in config_files():
        slug = f.stem
        body = _json_live(slug) or {}
        try:
            current = history(slug, 1)[0]["body"]
        except LiveStoreError:
            current = None
        if current == body or (current is not None and not body):
            skipped += 1
            continue
        put(slug, body, backup=False)
        wrote += 1
    try:
        wns.make_backup()
    except OSError as e:
        print(f"warning: backup failed: {e}", file=sys.stderr)
    return wrote, skipped


def _splice_out_live(text: str) -> str:
    """wns._splice_out_key handles a member on its own line; fall back to one written inline
    after a comma (`},    "live": {...}`), which hdfcbank.json has."""
    new = wns._splice_out_key(text, "live")
    if new != text:
        return new
    m = re.search(r'(,[ \t]*)"live":', text)
    if m is None:
        return text
    val_start = text.index("{", m.end())
    _, val_end = json.JSONDecoder().raw_decode(text, val_start)
    if text[val_end:val_end + 1] == ",":
        end = val_end + 1
        while text[end:end + 1] in " \t":
            end += 1
        return text[:m.start() + len(m.group(1))] + text[end:]
    return text[:m.start()] + text[val_end:]


def strip_all() -> list[str]:
    """Drop `live` from every config whose DB copy is identical. Refuses otherwise."""
    done = []
    for f in config_files():
        body = _json_live(f.stem)
        if body is None:
            continue
        if history(f.stem, 1)[0]["body"] != body:
            raise LiveStoreError(f"{f.name}: DB copy differs from the config; run `import` first")
        text = f.read_text(encoding="utf-8")
        new = _splice_out_live(text)
        before, after = json.loads(text), json.loads(new)
        before.pop("live")
        if before != after:
            raise LiveStoreError(f"{f.name}: splice changed more than live; file left untouched")
        f.write_text(new, encoding="utf-8")
        done.append(f.name)
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("put", help="record a new live block for SLUG from a JSON file ('-' = stdin)")
    p.add_argument("slug"); p.add_argument("file")
    s = sub.add_parser("show", help="print the latest live block"); s.add_argument("slug")
    h = sub.add_parser("history", help="list recent runs (newest first)")
    h.add_argument("slug"); h.add_argument("-n", type=int, default=5)
    sub.add_parser("status", help="latest as_of per stock")
    sub.add_parser("import", help="one-time: load every config's JSON live block into the DB")
    sub.add_parser("strip", help="one-time: drop live from config JSON (only where the DB holds an identical copy)")
    a = ap.parse_args()
    try:
        if a.cmd == "put":
            raw = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
            print(f"recorded row {put(a.slug, json.loads(raw))} for {slug_of(a.slug)}")
        elif a.cmd == "show":
            print(json.dumps(read(a.slug), indent=2, ensure_ascii=False))
        elif a.cmd == "history":
            for r in history(a.slug, a.n):
                print(f"{r['id']:>6}  as_of={r['as_of']}  recorded={r['recorded_at']}  keys={len(r['body'])}")
        elif a.cmd == "status":
            for f in config_files():
                try:
                    r = history(f.stem, 1)[0]
                    print(f"{r['as_of'] or '-':<12} {f.stem}")
                except LiveStoreError:
                    print(f"{'(no row)':<12} {f.stem}")
        elif a.cmd == "import":
            print("wrote %d, skipped %d" % import_all())
        elif a.cmd == "strip":
            done = strip_all()
            print(f"stripped live from {len(done)} configs")
    except (LiveStoreError, wns.WatchNextError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
