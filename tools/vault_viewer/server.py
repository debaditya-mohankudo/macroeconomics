"""Read-only Obsidian vault viewer.

    uv run python tools/vault_viewer/server.py [--vault DIR] [--port 8765]

Guarantees: binds 127.0.0.1 only; answers GET/HEAD only (everything else is 405);
every path is resolved and must stay inside the vault; Host header is checked
(DNS-rebinding guard); only .md and a fixed set of media extensions are served.
Nothing here opens a file for writing.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

DEFAULT_VAULT = Path.home() / "Library/Mobile Documents/iCloud~md~obsidian/Documents"
STATIC = Path(__file__).parent / "static"
MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".pdf"}
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
MAX_NOTE_BYTES = 2_000_000


class Index:
    """In-memory snapshot of the vault: tree, search text, link graph."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.lock = threading.Lock()
        self.reload()

    def reload(self) -> None:
        notes: dict[str, dict] = {}
        for p in self.root.rglob("*.md"):
            rel = p.relative_to(self.root)
            if any(part.startswith(".") for part in rel.parts):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")[:MAX_NOTE_BYTES]
                mtime = p.stat().st_mtime
            except OSError:
                continue
            notes[rel.as_posix()] = {
                "text": text,
                "lower": text.lower(),
                "mtime": mtime,
                "links": [m.strip() for m in WIKILINK.findall(text)],
            }
        by_stem: dict[str, list[str]] = {}
        for path in notes:
            by_stem.setdefault(Path(path).stem.lower(), []).append(path)
        backlinks: dict[str, list[str]] = {p: [] for p in notes}
        for src, n in notes.items():
            for target in n["links"]:
                dest = self._resolve(target, by_stem, notes)
                if dest and dest != src and src not in backlinks[dest]:
                    backlinks[dest].append(src)
        with self.lock:
            self.notes, self.by_stem, self.backlinks = notes, by_stem, backlinks

    @staticmethod
    def _resolve(target: str, by_stem, notes) -> str | None:
        t = target.strip()
        if t + ".md" in notes:
            return t + ".md"
        if t in notes:
            return t
        hits = by_stem.get(Path(t).stem.lower())
        if not hits:
            return None
        return sorted(hits, key=len)[0]

    def resolve(self, target: str) -> str | None:
        return self._resolve(target, self.by_stem, self.notes)

    def tree(self) -> list[dict]:
        return [{"p": p, "m": int(n["mtime"])} for p, n in sorted(self.notes.items())]

    def search(self, q: str, limit: int = 60) -> list[dict]:
        terms = [t for t in q.lower().split() if t]
        if not terms:
            return []
        out = []
        for path, n in self.notes.items():
            stem = Path(path).stem.lower()
            if not all(t in n["lower"] or t in path.lower() for t in terms):
                continue
            score = sum(10 for t in terms if t in stem) + sum(2 for t in terms if t in path.lower())
            score += min(sum(n["lower"].count(t) for t in terms), 20)
            first = n["lower"].find(terms[0])
            snippet = ""
            if first >= 0:
                a, b = max(0, first - 60), first + 140
                snippet = n["text"][a:b].replace("\n", " ")
            out.append({"p": path, "s": score, "snip": snippet})
        out.sort(key=lambda r: (-r["s"], r["p"]))
        return out[:limit]


class Handler(BaseHTTPRequestHandler):
    index: Index
    server_version = "VaultViewer"

    def log_message(self, *a):  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-src 'self'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _safe(self, rel: str) -> Path | None:
        try:
            p = (self.index.root / unquote(rel)).resolve()
            p.relative_to(self.index.root)
        except (ValueError, OSError):
            return None
        if any(part.startswith(".") for part in p.relative_to(self.index.root).parts):
            return None
        return p

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._json({"error": "bad host"}, 403)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        ix = self.index
        if u.path in ("/", "/index.html"):
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path in ("/app.js", "/app.css"):
            ctype = "text/javascript" if u.path.endswith("js") else "text/css"
            return self._send(200, (STATIC / u.path[1:]).read_bytes(), ctype + "; charset=utf-8")
        if u.path == "/api/tree":
            return self._json(ix.tree())
        if u.path == "/api/reload":
            ix.reload()
            return self._json({"notes": len(ix.notes)})
        if u.path == "/api/search":
            return self._json(ix.search(q.get("q", "")))
        if u.path == "/api/resolve":
            return self._json({"p": ix.resolve(q.get("t", ""))})
        if u.path == "/api/note":
            path = q.get("path", "")
            n = ix.notes.get(path)
            if n is None:
                return self._json({"error": "not found"}, 404)
            links = [{"t": t, "p": ix.resolve(t)} for t in dict.fromkeys(n["links"])]
            return self._json({"p": path, "text": n["text"], "mtime": int(n["mtime"]),
                               "links": links, "backlinks": sorted(ix.backlinks.get(path, []))})
        if u.path == "/raw":
            p = self._safe(q.get("path", ""))
            if p is None or p.suffix.lower() not in MEDIA or not p.is_file():
                return self._json({"error": "not found"}, 404)
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            extra = {"Content-Security-Policy": "sandbox"} if p.suffix.lower() == ".svg" else None
            return self._send(200, p.read_bytes(), ctype, extra)
        if u.path == "/api/attachment":  # resolve a bare embed name like ![[pic.png]]
            name = Path(q.get("name", "")).name.lower()
            for p in ix.root.rglob("*"):
                if p.name.lower() == name and p.suffix.lower() in MEDIA \
                        and not any(s.startswith(".") for s in p.relative_to(ix.root).parts):
                    return self._json({"p": p.relative_to(ix.root).as_posix()})
            return self._json({"p": None})
        return self._json({"error": "not found"}, 404)

    do_HEAD = do_GET  # noqa: N815

    def _deny(self):
        self._json({"error": "read-only viewer"}, 405)

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _deny  # noqa: N815


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    Handler.index = Index(a.vault)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"{len(Handler.index.notes)} notes  ->  http://127.0.0.1:{a.port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
