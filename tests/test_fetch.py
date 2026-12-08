"""stock_tracker.utils.fetch against a real local server."""
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx2
import pytest

from stock_tracker.utils.fetch import http_get, http_post


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/ua")
            self.end_headers()
            return
        if self.path in ("/set-cookie", "/cookie"):
            self.send_response(200)
            if self.path == "/set-cookie":
                self.send_header("Set-Cookie", "seen=1; Path=/")
            self.end_headers()
            self.wfile.write(self.headers.get("Cookie", "").encode())
            return
        self.send_response(200 if self.path == "/ua" else int(self.path[1:]))
        self.end_headers()
        self.wfile.write(self.headers["User-Agent"].encode())

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200 if self.path == "/echo" else int(self.path[1:]))
        self.end_headers()
        self.wfile.write(self.headers["Content-Type"].encode() + b" " + body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def base():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def test_site_header_is_sent_and_redirect_followed(base):
    assert http_get(base + "/moved", timeout=5, headers={"User-Agent": "curl/8.7.1"}) == b"curl/8.7.1"


def test_default_user_agent_is_not_a_browser(base):
    assert not http_get(base + "/ua", timeout=5).startswith(b"Mozilla")


@pytest.mark.parametrize("status", [403, 500])
def test_error_status_raises(base, status):
    with pytest.raises(httpx2.HTTPStatusError):
        http_get(f"{base}/{status}", timeout=5)


def test_post_sends_body_and_header(base):
    assert http_post(base + "/echo", content=b"a=1", timeout=5,
                     headers={"Content-Type": "text/x"}) == b"text/x a=1"


def test_post_error_status_raises(base):
    with pytest.raises(httpx2.HTTPStatusError):
        http_post(base + "/403", content=b"", timeout=5)


def test_cookies_do_not_carry_between_calls(base):
    http_get(base + "/set-cookie", timeout=5)
    assert http_get(base + "/cookie", timeout=5) == b""


def test_graph_metrics_by_file_path_can_import_the_package(tmp_path):
    """The package is not installed; `freshness` imports stock_tracker as the loaders do."""
    script = Path(__file__).parents[1] / "stock_tracker" / "utils" / "graph_metrics.py"
    run = subprocess.run([sys.executable, str(script), "--db", str(tmp_path / "m.db"), "freshness"],
                         capture_output=True, text=True, cwd=tmp_path, env={})
    assert run.returncode == 0, run.stderr
