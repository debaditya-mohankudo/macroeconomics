"""Synchronous HTTP GET and POST with the behaviour every loader wants."""
from __future__ import annotations

from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx2

# Shared so repeat calls to a host reuse the connection and the TLS context is
# built once. No cookie is stored: each request stays independent.
_client = httpx2.Client(follow_redirects=True,
                        cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[])))


def http_get(url: str, *, timeout: float, headers: dict[str, str] | None = None) -> bytes:
    """The response body. Follows redirects and raises httpx2.HTTPStatusError
    on a 4xx/5xx (any non-2xx final status).

    No User-Agent is added: `headers` carries whatever a site needs, and the
    library default is what FRED requires (it stalls a browser one).
    `timeout` applies to each network operation, not the whole download.
    """
    r = _client.get(url, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.content


def http_post(url: str, *, content: bytes, timeout: float,
              headers: dict[str, str] | None = None) -> bytes:
    """`http_get` for a POST of an already-encoded body; the caller sets
    Content-Type in `headers`."""
    r = _client.post(url, content=content, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.content
