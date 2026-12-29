"""Tests for httpx PinnedIPBackend, redirect stripping, downgrade block, and byte cap ([PY-05])."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import EnvironmentType
from vtron.security.ssrf_guard import CanonicalOrigin, SSRFGuard
from vtron.services.http_client import fetch_url_pinned


@pytest.fixture()
def redirect_servers() -> Iterator[tuple[str, str]]:
    class OrigHandler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/cross":
                self.send_response(302)
                self.send_header("Location", f"{other_url}/echo-auth")
                self.end_headers()
            elif self.path == "/downgrade":
                self.send_response(302)
                self.send_header("Location", "http://example.com/")
                self.end_headers()
            else:
                body = f"host={self.headers.get('Host', '')}".encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    class OtherHandler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            has_auth = "YES" if self.headers.get("Authorization") else "NO"
            has_cookie = "YES" if self.headers.get("Cookie") else "NO"
            body = f"auth={has_auth};cookie={has_cookie}".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    s1 = ThreadingHTTPServer(("127.0.0.1", 0), OrigHandler)
    s2 = ThreadingHTTPServer(("127.0.0.1", 0), OtherHandler)
    other_url = f"http://127.0.0.1:{s2.server_address[1]}"
    orig_url = f"http://127.0.0.1:{s1.server_address[1]}"
    t1 = threading.Thread(target=s1.serve_forever, daemon=True)
    t2 = threading.Thread(target=s2.serve_forever, daemon=True)
    t1.start()
    t2.start()
    try:
        yield orig_url, other_url
    finally:
        s1.shutdown()
        s2.shutdown()
        s1.server_close()
        s2.server_close()


async def test_pinned_http_preserves_host_and_non_default_port(
    local_target_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    port = int(local_target_url.rsplit(":", 1)[1])
    guard = SSRFGuard(
        blocked_self_ports={8000},
        registered_origins=[CanonicalOrigin("http", "pinned.localtest", port)],
    )
    loop = asyncio.get_running_loop()
    orig_getaddrinfo = loop.getaddrinfo
    calls = 0

    async def fake_gai(host: str, p: int, *args: object, **kwargs: object) -> list[object]:
        nonlocal calls
        if host == "pinned.localtest":
            calls += 1
            return [(2, 1, 6, "", ("127.0.0.1", p))]
        return await orig_getaddrinfo(host, p, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(loop, "getaddrinfo", fake_gai)

    res = await fetch_url_pinned(
        f"http://pinned.localtest:{port}/echo-auth",
        ssrf_guard=guard,
        env_type=EnvironmentType.LOCAL,
    )
    assert res.status_code == 200
    assert res.pinned_ip == "127.0.0.1"
    assert f"host=pinned.localtest:{port}".encode() in res.body_bytes
    assert calls == 1


async def test_cross_origin_redirect_strips_auth_and_cookie(
    redirect_servers: tuple[str, str],
) -> None:
    orig_url, other_url = redirect_servers
    p1 = int(orig_url.rsplit(":", 1)[1])
    p2 = int(other_url.rsplit(":", 1)[1])
    guard = SSRFGuard(
        registered_origins=[
            CanonicalOrigin("http", "127.0.0.1", p1),
            CanonicalOrigin("http", "127.0.0.1", p2),
        ]
    )
    res = await fetch_url_pinned(
        f"{orig_url}/cross",
        ssrf_guard=guard,
        env_type=EnvironmentType.LOCAL,
        headers={"Authorization": "Bearer secret", "Cookie": "sid=abc"},
    )
    assert res.status_code == 200
    assert res.body_bytes == b"auth=NO;cookie=NO"
    assert res.redirects_followed == 1


async def test_redirect_to_metadata_blocked(local_target_url: str) -> None:
    port = int(local_target_url.rsplit(":", 1)[1])
    guard = SSRFGuard(registered_origins=[CanonicalOrigin("http", "127.0.0.1", port)])
    with pytest.raises(VtronError) as exc_info:
        await fetch_url_pinned(
            f"{local_target_url}/ssrf-redirect",
            ssrf_guard=guard,
            env_type=EnvironmentType.LOCAL,
        )
    assert exc_info.value.error_code == ErrorCode.SSRF_BLOCKED


async def test_streaming_byte_cap_aborts_immediately(local_target_url: str) -> None:
    port = int(local_target_url.rsplit(":", 1)[1])
    guard = SSRFGuard(registered_origins=[CanonicalOrigin("http", "127.0.0.1", port)])
    with pytest.raises(VtronError) as exc_info:
        await fetch_url_pinned(
            f"{local_target_url}/huge",
            ssrf_guard=guard,
            env_type=EnvironmentType.LOCAL,
            max_bytes=64 * 1024,
        )
    assert exc_info.value.error_code == ErrorCode.RESPONSE_TOO_LARGE


async def test_self_signed_tls_rejected_outside_local_dev() -> None:
    guard = SSRFGuard()
    with pytest.raises(VtronError) as exc_info:
        await fetch_url_pinned(
            "https://example.com/",
            ssrf_guard=guard,
            env_type=EnvironmentType.PROD,
            allow_self_signed_tls=True,
        )
    assert exc_info.value.error_code == ErrorCode.SCHEMA_VALIDATION_FAILED


async def test_https_to_http_downgrade_blocked() -> None:
    import httpx

    from vtron.services import http_client as hc

    class DowngradeTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"Location": "http://example.com/insecure"})

    guard = SSRFGuard()

    orig_factory = hc._make_pinned_transport
    try:
        hc._make_pinned_transport = lambda _b, _s: DowngradeTransport()  # type: ignore[assignment,return-value]
        with pytest.raises(VtronError) as exc_info:
            await fetch_url_pinned(
                "https://example.com/start",
                ssrf_guard=guard,
                env_type=EnvironmentType.STAGING,
            )
        assert exc_info.value.error_code == ErrorCode.SCHEME_DOWNGRADE_BLOCKED
    finally:
        hc._make_pinned_transport = orig_factory
