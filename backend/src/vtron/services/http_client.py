"""Pinned-IP httpx client with manual redirects, downgrade block, and streaming cap ([PY-05])."""

from __future__ import annotations

import contextvars
import ssl
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

import httpcore
import httpx

from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import EnvironmentType
from vtron.security.ssrf_guard import SSRFGuard

_ACTIVE_SCHEME: contextvars.ContextVar[str] = contextvars.ContextVar(
    "vtron_active_scheme", default="http"
)

_SENSITIVE_REDIRECT_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "x-api-key",
        "x-auth-token",
        "x-csrf-token",
        "x-vtron-csrf",
        "x-xsrf-token",
    }
)


class PinnedIPBackend(httpcore.AsyncNetworkBackend):
    """httpcore backend resolving once via SSRFGuard and connecting directly to pinned IP.

    Because httpx/httpcore keep the original request URL intact, Host header (including
    non-default ports), TLS SNI, certificate hostname verification, and connection pool
    keys all bind to the original hostname while the TCP socket connects to the pinned IP.
    """

    def __init__(
        self,
        ssrf_guard: SSRFGuard,
        *,
        inner: httpcore.AsyncNetworkBackend | None = None,
    ) -> None:
        self._guard = ssrf_guard
        self._inner = inner if inner is not None else httpcore.AnyIOBackend()
        self.last_pinned_ip: str | None = None
        self.resolve_calls: int = 0

    async def connect_tcp(  # noqa: ASYNC109
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        scheme = _ACTIVE_SCHEME.get()
        self.resolve_calls += 1
        pinned_ip = await self._guard.resolve_host_and_pin(host, port, scheme=scheme)
        self.last_pinned_ip = pinned_ip
        return await self._inner.connect_tcp(
            pinned_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(  # noqa: ASYNC109
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise VtronError(
            ErrorCode.SSRF_BLOCKED,
            "Unix domain sockets are forbidden for target HTTP requests.",
        )

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


@dataclass(frozen=True, slots=True)
class PinnedHttpResult:
    final_url: str
    status_code: int
    headers: dict[str, str]
    body_bytes: bytes
    redirects_followed: int
    pinned_ip: str | None
    tls_used: bool
    redirect_history: tuple[str, ...]
    auth_wall_hint: bool


def _build_ssl_context(*, allow_self_signed: bool, env_type: EnvironmentType) -> ssl.SSLContext:
    """Build explicit SSLContext; self-signed override strictly gated to local/dev."""
    if allow_self_signed:
        if env_type not in {EnvironmentType.LOCAL, EnvironmentType.DEV}:
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                "Self-signed TLS override is forbidden outside local/dev environments.",
                retryable=False,
            )
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context()


def _strip_sensitive_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in _SENSITIVE_REDIRECT_HEADERS}


def _make_pinned_transport(
    backend: PinnedIPBackend,
    ssl_context: ssl.SSLContext,
) -> httpx.AsyncHTTPTransport:
    transport = httpx.AsyncHTTPTransport(
        verify=ssl_context,
        http1=True,
        http2=False,
        trust_env=False,
        limits=httpx.Limits(max_keepalive_connections=0, max_connections=4),
    )
    # Attach custom pinned backend directly to httpcore AsyncConnectionPool — fail closed!
    pool = transport._pool
    if not hasattr(pool, "_network_backend"):
        raise RuntimeError(
            "httpcore AsyncConnectionPool missing _network_backend; refusing unpinned HTTP client."
        )
    pool._network_backend = backend
    return transport


async def fetch_url_pinned(
    url: str,
    *,
    ssrf_guard: SSRFGuard,
    env_type: EnvironmentType,
    allow_self_signed_tls: bool = False,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body_bytes: bytes | None = None,
    max_redirects: int = 5,
    max_bytes: int = 256 * 1024,
    timeout_s: float = 15.0,
    inner_backend: httpcore.AsyncNetworkBackend | None = None,
) -> PinnedHttpResult:
    """Fetch a URL using pinned-IP sockets, manual redirects, downgrade block, and byte cap."""
    active_method = method.strip().upper()
    ssl_context = _build_ssl_context(
        allow_self_signed=allow_self_signed_tls,
        env_type=env_type,
    )
    current_target = ssrf_guard.validate_url(url)
    initial_origin = current_target.origin
    active_headers = dict(headers or {})
    # Force identity encoding to prevent gzip/brotli decompression bomb amplification
    if not any(k.lower() == "accept-encoding" for k in active_headers):
        active_headers["Accept-Encoding"] = "identity"
    active_body = body_bytes
    redirect_history: list[str] = []
    auth_wall_hint = False

    backend = PinnedIPBackend(ssrf_guard, inner=inner_backend)
    transport = _make_pinned_transport(backend, ssl_context)

    try:
        async with httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            http2=False,
            timeout=httpx.Timeout(timeout_s),
        ) as client:
            for hop in range(max_redirects + 1):
                token = _ACTIVE_SCHEME.set(current_target.scheme)
                try:
                    stream_kwargs: dict[str, Any] = {"headers": active_headers}
                    if active_body is not None and active_method in {"POST", "PUT", "PATCH"}:
                        stream_kwargs["content"] = active_body
                    async with client.stream(
                        active_method,
                        current_target.url,
                        **stream_kwargs,
                    ) as response:
                        status = response.status_code
                        resp_headers = {str(k): str(v) for k, v in response.headers.items()}

                        # Manual redirect handling with scheme-downgrade block & header stripping
                        if status in {301, 302, 303, 307, 308} and "location" in response.headers:
                            if hop >= max_redirects:
                                raise VtronError(
                                    ErrorCode.ENV_UNREACHABLE,
                                    f"Exceeded maximum redirect hops ({max_redirects}).",
                                    "Verify the application does not have a redirect loop.",
                                )
                            raw_location = response.headers["location"]
                            next_abs = urljoin(current_target.url, raw_location)
                            next_target = ssrf_guard.validate_url(next_abs)

                            # Forbid https -> http downgrade
                            if current_target.scheme == "https" and next_target.scheme == "http":
                                raise VtronError(
                                    ErrorCode.SCHEME_DOWNGRADE_BLOCKED,
                                    "Blocked insecure redirect downgrade from https:// to http://.",
                                    "Configure the target application to redirect over HTTPS.",
                                )

                            # Strip Authorization/Cookie on ANY cross-origin redirect
                            if next_target.origin.as_tuple() != initial_origin.as_tuple():
                                active_headers = _strip_sensitive_headers(active_headers)
                            elif next_target.origin.as_tuple() != current_target.origin.as_tuple():
                                active_headers = _strip_sensitive_headers(active_headers)

                            if status == 303 or (status in {301, 302} and active_method == "POST"):
                                active_method = "GET"
                                active_body = None

                            loc_lower = next_target.path_and_query.lower()
                            if any(
                                p in loc_lower for p in ("/login", "/signin", "/auth", "/sso")
                            ):
                                auth_wall_hint = True

                            redirect_history.append(current_target.url)
                            current_target = next_target
                            continue

                        # Reject unexpected compressed Content-Encoding (identity requested)
                        content_encoding = resp_headers.get("content-encoding", "").strip().lower()
                        if content_encoding and content_encoding != "identity":
                            raise VtronError(
                                ErrorCode.RESPONSE_TOO_LARGE,
                                f"Rejected unexpected compressed Content-Encoding: "
                                f"{content_encoding!r} (identity requested).",
                                "Configure the target endpoint to honor Accept-Encoding: identity.",
                            )

                        # Streaming read aborting immediately past max_bytes post-decompression
                        buf = bytearray()
                        async for chunk in response.aiter_bytes(chunk_size=8192):
                            buf.extend(chunk)
                            if len(buf) > max_bytes:
                                raise VtronError(
                                    ErrorCode.RESPONSE_TOO_LARGE,
                                    f"Response body exceeded max allowed size ({max_bytes} bytes).",
                                    "Target returned an oversized payload; probe a lighter route.",
                                )

                        if status in {401, 403}:
                            auth_wall_hint = True

                        return PinnedHttpResult(
                            final_url=current_target.url,
                            status_code=status,
                            headers=resp_headers,
                            body_bytes=bytes(buf),
                            redirects_followed=hop,
                            pinned_ip=backend.last_pinned_ip,
                            tls_used=current_target.scheme == "https",
                            redirect_history=tuple(redirect_history),
                            auth_wall_hint=auth_wall_hint,
                        )
                finally:
                    _ACTIVE_SCHEME.reset(token)
    except VtronError:
        raise
    except httpx.TimeoutException as exc:
        raise VtronError(
            ErrorCode.ENV_UNREACHABLE,
            f"HTTP request timed out after {timeout_s:.0f}s.",
            "Confirm the target app is running and responsive.",
        ) from exc
    except httpx.HTTPError as exc:
        raise VtronError(
            ErrorCode.ENV_UNREACHABLE,
            f"HTTP connection failed: {type(exc).__name__}",
            "Confirm the target URL is reachable and TLS certificates are valid.",
        ) from exc

    raise VtronError(
        ErrorCode.ENV_UNREACHABLE,
        "Exhausted redirect hops without receiving a final HTTP response.",
    )
