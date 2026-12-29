"""Security tests for SSRFGuard ([PY-04]) and AuthenticatingEgressProxy."""

from __future__ import annotations

import asyncio
import base64
import ipaddress

import pytest

from vtron.errors import ErrorCode, VtronError
from vtron.security.egress_proxy import AuthenticatingEgressProxy
from vtron.security.ssrf_guard import CanonicalOrigin, SSRFGuard


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://[::ffff:169.254.169.254]/",
        "http://2852039166/latest/meta-data/",
        "http://0xa9fea9fe/latest/meta-data/",
        "http://0251.0376.0251.0376/",
        "http://127.1/",
        "http://0177.0.0.1/",
        "http://0x7f.0.0.1/",
        "http://[64:ff9b::169.254.169.254]/",
        "http://[64:ff9b:1::c000:0201]/",
        "http://[::169.254.169.254]/",
        "http://[2002:a9fe:a9fe::]/",
        "http://[2001:0000:4136:e378:8000:63bf:3fff:fdd2]/",
        "http://[fe80::1%25eth0]/",
        "http://[fe80::1%eth0]/",
        "http://[fd00:ec2::254]/",
        "http://100.100.100.200/",
        "http://100.64.0.1/",
        "http://198.18.0.1/",
        "http://[::]/",
        "http://[ff02::1]/",
        "http://localhost./",
        "http://metadata.google.internal./",
        "http://metadata.google.internal/",
        "http://metadata.azure.internal/",
        "http://user:pass@example.com/",
        "http://example.com\\@127.0.0.1/",
        "http://127.0.0.1.nip.io/",
        "http://127.0.0.1.sslip.io/",
        "http://127.0.0.1.xip.io/",
        "http://app.localtest.me/",
        "http://printer.local/",
        "http://host.docker.internal/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/",
    ],
)
def test_ssrf_blocks_encoded_metadata_transition_and_bypass_urls(bad_url: str) -> None:
    guard = SSRFGuard(blocked_self_ports={8000})
    with pytest.raises(VtronError) as exc_info:
        guard.validate_url(bad_url)
    assert exc_info.value.error_code == ErrorCode.SSRF_BLOCKED


@pytest.mark.parametrize(
    "self_url",
    [
        "http://127.0.0.1:8000/",
        "http://localhost:8000/",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]:8000/",
        "http://0.0.0.0:8000/",
    ],
)
def test_ssrf_blocks_self_port_across_all_loopback_aliases(self_url: str) -> None:
    reg = [CanonicalOrigin("http", "127.0.0.1", 8000), CanonicalOrigin("http", "localhost", 8000)]
    guard = SSRFGuard(blocked_self_ports={8000}, registered_origins=reg)
    with pytest.raises(VtronError) as exc_info:
        guard.validate_url(self_url)
    assert exc_info.value.error_code == ErrorCode.SSRF_BLOCKED


def test_ssrf_allows_only_registered_loopback_origin() -> None:
    reg = [CanonicalOrigin("http", "127.0.0.1", 5173)]
    guard = SSRFGuard(blocked_self_ports={8000}, registered_origins=reg)
    target = guard.validate_url("http://127.0.0.1:5173/app", require_registered_origin=True)
    assert target.port == 5173
    with pytest.raises(VtronError) as exc_info:
        guard.validate_url("http://127.0.0.1:9999/", require_registered_origin=True)
    assert exc_info.value.error_code == ErrorCode.SSRF_BLOCKED


def test_ssrf_rejects_unregistered_private_ip_and_allows_public_ip() -> None:
    guard = SSRFGuard(blocked_self_ports={8000})
    with pytest.raises(VtronError):
        guard.validate_ip(ipaddress.ip_address("192.168.1.50"), host="192.168.1.50", port=80)
    with pytest.raises(VtronError):
        guard.validate_ip(ipaddress.ip_address("10.0.0.5"), host="10.0.0.5", port=80)
    # Public IP (example) passes
    guard.validate_ip(ipaddress.ip_address("93.184.216.34"), host="example.com", port=80)


async def test_egress_proxy_requires_auth_strips_headers_and_pins_single_dns(
    local_target_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    port = int(local_target_url.rsplit(":", 1)[1])
    guard = SSRFGuard(
        blocked_self_ports={8000},
        registered_origins=[CanonicalOrigin("http", "rebind.test", port)],
    )

    resolve_calls = 0
    loop = asyncio.get_running_loop()
    orig_getaddrinfo = loop.getaddrinfo

    async def fake_getaddrinfo(host: str, p: int, *args: object, **kwargs: object) -> list[object]:
        nonlocal resolve_calls
        if host == "rebind.test":
            resolve_calls += 1
            if resolve_calls == 1:
                return [(2, 1, 6, "", ("127.0.0.1", p))]
            # Second lookup would return metadata IP (simulating DNS rebinding!)
            return [(2, 1, 6, "", ("169.254.169.254", p))]
        return await orig_getaddrinfo(host, p, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)

    async with AuthenticatingEgressProxy(guard) as proxy:
        # 1. Missing Proxy-Authorization -> 407
        r, w = await asyncio.open_connection("127.0.0.1", proxy.port)
        w.write(
            f"GET http://rebind.test:{port}/echo-auth HTTP/1.1\r\n"
            f"Host: rebind.test:{port}\r\n\r\n".encode()
        )
        await w.drain()
        unauth_resp = await r.read(4096)
        w.close()
        await w.wait_closed()
        assert b"407 Proxy Authentication Required" in unauth_resp

        # 2. Valid auth -> single DNS resolution, pinned IP connect, Proxy-* stripped upstream
        tok = base64.b64encode(f"{proxy.username}:{proxy.password}".encode()).decode("ascii")
        r2, w2 = await asyncio.open_connection("127.0.0.1", proxy.port)
        req = (
            f"GET http://rebind.test:{port}/echo-auth HTTP/1.1\r\n"
            f"Host: rebind.test:{port}\r\n"
            f"Proxy-Authorization: Basic {tok}\r\n"
            f"Proxy-Connection: keep-alive\r\n"
            f"\r\n"
        ).encode()
        w2.write(req)
        await w2.drain()
        resp = await r2.read()
        w2.close()
        await w2.wait_closed()
        assert b"200 OK" in resp
        assert f"host=rebind.test:{port}".encode() in resp
        assert resolve_calls == 1
