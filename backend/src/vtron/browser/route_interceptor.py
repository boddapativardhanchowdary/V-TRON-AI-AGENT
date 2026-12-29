"""Defense-in-depth Playwright route & WebSocket interceptor.

HTTP-vs-HTTPS Proxy Split (Security Architecture):
1. `AuthenticatingEgressProxy` (primary network egress control in `security/egress_proxy.py`)
   performs single-lookup DNS resolution, canonical 128-bit IP validation, direct IP-pinned TCP
   connection, per-run Basic proxy authentication, CONNECT protocol peeking (TLS ClientHello /
   registered-HTTP WS upgrade), and raw byte caps. Because HTTPS is encrypted end-to-end inside a
   CONNECT tunnel, the proxy cannot inspect decrypted HTTPS methods, paths, redirects, or JSON keys.
2. `RouteInterceptor` (this module, attached via `context.route()` and
   `context.route_web_socket()`) inspects decrypted HTTP AND HTTPS requests inside the browser:
   enforcing registered origins, `SSRFGuard`, `ProdPolicyGuard` (side-effect GETs, mutations,
   `307`/`308` write redirects, `sendBeacon`, WS mutations), `https->http` downgrade prevention,
   `Accept-Encoding: identity` & pre-body `Content-Length`/`Content-Encoding` bomb rejection,
   per-hop redirect policy/rate/request-budget enforcement, token-bucket rate limiting, header
   stripping on cross-origin redirects, and secret-redacted API/network/console capture (keys ONLY).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

from vtron.browser.url_normalizer import extract_api_path_template, strip_url_secrets
from vtron.clock import Clock
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import ApiSafetyClass, EnvironmentType
from vtron.security.prod_policy import assert_prod_not_expired
from vtron.security.sanitizer import DataSanitizer
from vtron.security.ssrf_guard import CanonicalOrigin, SSRFGuard

MAX_RESPONSE_BODY_BYTES = 2 * 1024 * 1024  # 2 MB hard cap
MAX_SUBRESOURCE_BODY_BYTES = 2 * 1024 * 1024
FETCH_TIMEOUT_MS = 15_000
MAX_NETWORK_RING_EVENTS = 250
MAX_CONSOLE_RING_EVENTS = 200
MAX_REDIRECT_HOPS = 5
MAX_LOGIN_POSTS_ON_PROD = 2

_SENSITIVE_REDIRECT_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "cookie",
        "proxy-authorization",
        "x-api-key",
        "x-auth-token",
        "x-csrf-token",
        "x-xsrf-token",
        "x-vtron-csrf",
    }
)

_SIDE_EFFECT_GET_RE = re.compile(
    r"(?i)/(logout|signout|sign-out|unsubscribe|delete|remove|reset-password|cancel|"
    r"deactivate|purge|revoke|close-account|confirm|charge)(?:/|$|\?)"
)
_DESTRUCTIVE_PATH_RE = re.compile(
    r"(?i)/(checkout/confirm|pay|purchase|refund|charge|donate|transfer|wire|"
    r"delete-account|close-account|purge|truncate|drop|revoke)"
)
_STATIC_EXT_RE = re.compile(
    r"(?i)\.(?:png|jpg|jpeg|webp|gif|svg|ico|css|woff2?|ttf|eot|map|mp4|webm)(?:\?|$)"
)
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_DYNAMIC_SECRET_KEY_RE = re.compile(r"^[A-Za-z0-9._~+/=-]{28,}$")


def classify_api_safety(method: str, path_template: str) -> ApiSafetyClass:
    m = method.upper()
    if m in {"GET", "HEAD", "OPTIONS"}:
        return ApiSafetyClass.READ_ONLY
    if m == "DELETE" or _DESTRUCTIVE_PATH_RE.search(path_template):
        return ApiSafetyClass.IRREVERSIBLE_EXTERNAL
    return ApiSafetyClass.REVERSIBLE_WRITE


def _scrub_json_key(raw_key: str, sanitizer: DataSanitizer | None) -> str:
    clean = sanitizer.scrub_text(raw_key) if sanitizer is not None else raw_key
    if _DYNAMIC_SECRET_KEY_RE.fullmatch(clean) and any(c.isdigit() for c in clean):
        return "<DYNAMIC_KEY>"
    return clean[:64]


def extract_json_keys_only(
    raw_bytes: bytes,
    *,
    max_keys: int = 40,
    sanitizer: DataSanitizer | None = None,
) -> list[str]:
    """Return sorted JSON field NAMES ONLY (never values; scrubs dynamic/secret-like keys)."""
    if not raw_bytes or len(raw_bytes) > 512 * 1024:
        return []
    try:
        parsed = json.loads(raw_bytes.decode("utf-8", errors="ignore"))
    except (ValueError, TypeError):
        return []
    keys: set[str] = set()

    def _walk(obj: object, prefix: str = "", depth: int = 0) -> None:
        if depth > 2 or len(keys) >= max_keys:
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                if not isinstance(k, str):
                    continue
                safe_k = _scrub_json_key(k, sanitizer)
                full = f"{prefix}.{safe_k}" if prefix else safe_k
                keys.add(full)
                if isinstance(v, dict | list):
                    _walk(v, full, depth + 1)
        elif isinstance(obj, list) and obj:
            _walk(obj[0], f"{prefix}[]" if prefix else "[]", depth + 1)

    _walk(parsed)
    return sorted(keys)[:max_keys]


def _origin_tuple(url: str) -> CanonicalOrigin:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    default_port = 443 if scheme in {"https", "wss"} else 80
    port = parts.port if parts.port is not None else default_port
    return CanonicalOrigin(scheme=scheme, host=host, port=port)


def _check_response_headers_safe(
    headers_lower: dict[str, str],
    *,
    max_bytes: int = MAX_RESPONSE_BODY_BYTES,
) -> ErrorCode | None:
    """Reject compressed bomb encodings and oversized Content-Length BEFORE reading body."""
    content_enc = headers_lower.get("content-encoding", "").strip().lower()
    if content_enc and content_enc not in {"identity", "none"}:
        return ErrorCode.RESPONSE_TOO_LARGE
    raw_cl = headers_lower.get("content-length", "").strip()
    if raw_cl:
        try:
            cl_val = int(raw_cl)
        except ValueError:
            return ErrorCode.RESPONSE_TOO_LARGE
        if cl_val < 0 or cl_val > max_bytes:
            return ErrorCode.RESPONSE_TOO_LARGE
    return None


class TokenBucketRateLimiter:
    """Async token-bucket limiter pacing all HTTP/XHR/subresource requests per crawl."""

    def __init__(self, rate_per_second: float, *, burst: float | None = None) -> None:
        self._rate = max(0.5, float(rate_per_second))
        self._capacity = max(1.0, burst if burst is not None else max(2.0, self._rate))
        self._tokens = self._capacity
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, *, max_wait_s: float = 5.0) -> bool:
        deadline = time.monotonic() + max_wait_s
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = max(0.0, now - self._last_refill)
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                self._last_refill = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return True
                wait_needed = (1.0 - self._tokens) / self._rate
            if time.monotonic() + wait_needed > deadline:
                return False
            await asyncio.sleep(min(wait_needed, 0.25))


@dataclass(slots=True)
class DiscoveredApiRecord:
    method: str
    path_template: str
    sample_status: int
    content_type: str | None
    requires_auth: bool
    request_keys: list[str]
    response_keys: list[str]
    safety_class: ApiSafetyClass
    observed_from_page_id: str | None = None


@dataclass(slots=True)
class CrawlNetworkState:
    max_http_requests: int = 1500
    requests_made: int = 0
    blocked_requests: int = 0
    failed_network_count: int = 0
    console_error_count: int = 0
    prod_login_posts_used: int = 0
    budget_exceeded: bool = False
    budget_warning_emitted: bool = False
    current_page_id: str | None = None
    last_resolved_doc_url: str | None = None
    last_resolved_doc_status: int = 0
    network_events: deque[dict[str, object]] = field(
        default_factory=lambda: deque(maxlen=MAX_NETWORK_RING_EVENTS)
    )
    console_events: deque[dict[str, object]] = field(
        default_factory=lambda: deque(maxlen=MAX_CONSOLE_RING_EVENTS)
    )
    discovered_apis: dict[tuple[str, str], DiscoveredApiRecord] = field(default_factory=dict)

    def record_network(self, entry: dict[str, object]) -> None:
        self.network_events.append(entry)

    def record_console(self, level: str, text: str) -> None:
        if level in {"error"}:
            self.console_error_count += 1
        self.console_events.append({"level": level, "text": text[:500]})

    def record_api(
        self,
        *,
        method: str,
        url: str,
        status: int,
        content_type: str | None,
        request_keys: list[str],
        response_keys: list[str],
        observed_from_page_id: str | None = None,
    ) -> None:
        m = method.upper()
        if m not in {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}:
            return
        tpl = extract_api_path_template(url)
        key = (m, tpl)
        existing = self.discovered_apis.get(key)
        req_auth = status in {401, 403} or (existing.requires_auth if existing else False)
        merged_req = sorted(set((existing.request_keys if existing else []) + request_keys))[:40]
        merged_res = sorted(set((existing.response_keys if existing else []) + response_keys))[:40]
        src_page = observed_from_page_id or self.current_page_id or (
            existing.observed_from_page_id if existing else None
        )
        safe_ct = (content_type or "").split(";", 1)[0].strip()[:120] or None
        self.discovered_apis[key] = DiscoveredApiRecord(
            method=m,
            path_template=tpl,
            sample_status=status,
            content_type=safe_ct,
            requires_auth=req_auth,
            request_keys=merged_req,
            response_keys=merged_res,
            safety_class=classify_api_safety(m, tpl),
            observed_from_page_id=src_page,
        )


def _is_api_like(resource_type: str, content_type: str | None, url: str) -> bool:
    if resource_type in {"xhr", "fetch"}:
        return True
    if content_type and "json" in content_type.lower():
        return True
    path_l = urlsplit(url).path.lower()
    return "/api/" in path_l and not _STATIC_EXT_RE.search(url)


def _is_prod_login_post_allowed(
    method: str,
    url: str,
    login_post_paths: frozenset[str],
    state: CrawlNetworkState,
) -> bool:
    if method.upper() != "POST":
        return False
    path = urlsplit(url).path or "/"
    if path not in login_post_paths:
        return False
    return state.prod_login_posts_used < MAX_LOGIN_POSTS_ON_PROD


def _check_request_policy(
    *,
    method: str,
    url: str,
    resource_type: str,
    initiator_scheme: str | None,
    ssrf_guard: SSRFGuard,
    env_type: EnvironmentType,
    prod_expires_at: str | None,
    prod_revoked_at: str | None,
    login_post_paths: frozenset[str],
    clock: Clock,
    state: CrawlNetworkState,
    reserve_budget: bool = True,
) -> str:
    """Validate single request against SSRF, downgrade, prod policy, and request budget.

    Returns the canonicalized URL string. Atomically reserves `requests_made` (and
    `prod_login_posts_used` for prod login POSTs) BEFORE awaiting the rate limiter.
    """
    if reserve_budget and state.requests_made >= state.max_http_requests:
        state.budget_exceeded = True
        raise VtronError(
            ErrorCode.BUDGET_EXHAUSTED,
            f"Crawl HTTP request cap ({state.max_http_requests}) reached.",
            "Reduce crawl scope or raise max_http_requests within server limits.",
        )

    validated = ssrf_guard.validate_url(url, require_registered_origin=True)

    if initiator_scheme and initiator_scheme.lower() == "https" and validated.scheme == "http":
        raise VtronError(
            ErrorCode.SCHEME_DOWNGRADE_BLOCKED,
            "Blocked https -> http scheme downgrade.",
            "Ensure all redirects and links stay on https://.",
        )

    m = method.upper()
    if env_type == EnvironmentType.PROD:
        assert_prod_not_expired(
            env_type=env_type,
            prod_expires_at=prod_expires_at,
            prod_revoked_at=prod_revoked_at,
            clock=clock,
        )
        if resource_type in {"ping", "beacon"}:
            raise VtronError(
                ErrorCode.PROD_READ_ONLY_BLOCKED,
                "Blocked sendBeacon / ping telemetry on production environment.",
            )
        if m in _WRITE_METHODS and not _is_prod_login_post_allowed(
            m, validated.url, login_post_paths, state
        ):
            raise VtronError(
                ErrorCode.PROD_READ_ONLY_BLOCKED,
                f"Blocked {m} mutation on read-only production environment.",
            )
        if m == "GET" and _SIDE_EFFECT_GET_RE.search(validated.path_and_query):
            raise VtronError(
                ErrorCode.PROD_READ_ONLY_BLOCKED,
                "Blocked side-effecting GET request on production environment.",
            )

    if reserve_budget:
        state.requests_made += 1
        if env_type == EnvironmentType.PROD and m == "POST":
            state.prod_login_posts_used += 1
    return validated.url


def _resolve_initiator_scheme(req: Any, headers_lower: dict[str, str]) -> str | None:
    try:
        frame = req.frame
        frame_url = str(frame.url) if frame is not None else ""
        if frame_url and not frame_url.startswith("about:"):
            sch = urlsplit(frame_url).scheme.lower()
            if sch:
                return sch
    except Exception:
        pass
    for hdr in ("origin", "referer"):
        val = headers_lower.get(hdr, "").strip()
        if val and val != "null":
            sch = urlsplit(val).scheme.lower()
            if sch:
                return sch
    return None


async def attach_route_interceptors(
    context: Any,
    *,
    ssrf_guard: SSRFGuard,
    env_type: EnvironmentType,
    rate_limit_rps: float,
    clock: Clock,
    sanitizer: DataSanitizer,
    state: CrawlNetworkState,
    prod_expires_at: str | None = None,
    prod_revoked_at: str | None = None,
    login_post_paths: tuple[str, ...] = (),
) -> TokenBucketRateLimiter:
    """Attach HTTP/HTTPS route(), WebSocket route_web_socket(), and console listeners."""
    limiter = TokenBucketRateLimiter(rate_limit_rps)
    login_paths_set = frozenset(p.strip() or "/" for p in login_post_paths)

    async def _handle_route(route: Any) -> None:
        req = route.request
        url = str(req.url)
        method = str(req.method).upper()
        resource_type = str(req.resource_type or "")
        req_headers_raw = dict(req.headers)
        req_headers_lower = {k.lower(): str(v) for k, v in req_headers_raw.items()}

        if resource_type == "serviceworker" or req_headers_lower.get("service-worker") == "script":
            state.blocked_requests += 1
            await route.abort("blockedbyclient")
            return
        if url.startswith(("data:", "blob:", "about:")):
            await route.continue_()
            return

        initiator_scheme = _resolve_initiator_scheme(req, req_headers_lower)
        try:
            canon_url = _check_request_policy(
                method=method,
                url=url,
                resource_type=resource_type,
                initiator_scheme=initiator_scheme,
                ssrf_guard=ssrf_guard,
                env_type=env_type,
                prod_expires_at=prod_expires_at,
                prod_revoked_at=prod_revoked_at,
                login_post_paths=login_paths_set,
                clock=clock,
                state=state,
                reserve_budget=True,
            )
        except VtronError as exc:
            state.blocked_requests += 1
            state.record_network(
                {
                    "method": method,
                    "url": strip_url_secrets(url, scrubber=sanitizer.scrub_text),
                    "status": 0,
                    "blocked": True,
                    "error_code": exc.error_code.value,
                }
            )
            await route.abort("blockedbyclient")
            return

        if not await limiter.acquire():
            state.blocked_requests += 1
            await route.abort("blockedbyclient")
            return

        req_keys: list[str] = []
        try:
            raw_post = req.post_data_buffer
            if raw_post:
                req_keys = extract_json_keys_only(bytes(raw_post), sanitizer=sanitizer)
        except Exception:
            req_keys = []

        # Force Accept-Encoding: identity to prevent gzip/brotli decompression bombs!
        base_fetch_headers = {
            k: v for k, v in req_headers_raw.items() if k.lower() != "accept-encoding"
        }
        base_fetch_headers["accept-encoding"] = "identity"

        is_main_nav = False
        try:
            is_main_nav = (
                resource_type == "document"
                and bool(req.is_navigation_request())
                and req.frame == req.frame.page.main_frame
            )
        except Exception:
            is_main_nav = resource_type == "document"

        max_bytes = (
            MAX_RESPONSE_BODY_BYTES
            if resource_type in {"document", "xhr", "fetch"}
            else MAX_SUBRESOURCE_BODY_BYTES
        )

        # Fetch all HTTP(S) resources with manual per-hop redirect validation, identity encoding,
        # explicit timeout, and pre-body Content-Encoding / Content-Length bomb checks.
        try:
            cur_url = canon_url
            cur_method = method
            cur_headers = dict(base_fetch_headers)
            cur_post_data: bytes | None = None
            try:
                raw_buf = req.post_data_buffer
                cur_post_data = bytes(raw_buf) if raw_buf is not None else None
            except Exception:
                cur_post_data = None
            orig_origin = _origin_tuple(canon_url)

            resp: Any = None
            body_bytes = b""
            headers_raw: dict[str, str] = {}
            headers_lower: dict[str, str] = {}
            status = 0

            for hop in range(MAX_REDIRECT_HOPS + 1):
                if hop > 0:
                    if not await limiter.acquire():
                        state.blocked_requests += 1
                        await route.abort("blockedbyclient")
                        return
                fetch_kwargs: dict[str, Any] = {
                    "url": cur_url,
                    "method": cur_method,
                    "headers": cur_headers,
                    "max_redirects": 0,
                    "timeout": FETCH_TIMEOUT_MS,
                }
                if cur_post_data is not None and cur_method in _WRITE_METHODS:
                    fetch_kwargs["post_data"] = cur_post_data
                resp = await route.fetch(**fetch_kwargs)

                status = int(resp.status)
                headers_raw = dict(resp.headers)
                headers_lower = {k.lower(): str(v) for k, v in headers_raw.items()}

                bad_hdr_code = _check_response_headers_safe(headers_lower, max_bytes=max_bytes)
                if bad_hdr_code is not None:
                    state.blocked_requests += 1
                    state.record_network(
                        {
                            "method": cur_method,
                            "url": strip_url_secrets(cur_url, scrubber=sanitizer.scrub_text),
                            "status": status,
                            "blocked": True,
                            "error_code": bad_hdr_code.value,
                        }
                    )
                    await route.abort("blockedbyclient")
                    return

                if 300 <= status < 400:
                    loc = headers_lower.get("location")
                    if not loc:
                        break
                    if hop >= MAX_REDIRECT_HOPS:
                        state.blocked_requests += 1
                        await route.abort("blockedbyclient")
                        return

                    next_raw = urljoin(cur_url, loc)
                    next_method = cur_method
                    cleared_body = False
                    if status == 303 or (status in {301, 302} and cur_method == "POST"):
                        next_method = "GET"
                        cur_post_data = None
                        cleared_body = True

                    # Re-run FULL request policy (SSRF, prod expiry, 307/308 write block, budget!)
                    cur_scheme = urlsplit(cur_url).scheme.lower()
                    try:
                        validated_next = _check_request_policy(
                            method=next_method,
                            url=next_raw,
                            resource_type=resource_type,
                            initiator_scheme=cur_scheme,
                            ssrf_guard=ssrf_guard,
                            env_type=env_type,
                            prod_expires_at=prod_expires_at,
                            prod_revoked_at=prod_revoked_at,
                            login_post_paths=login_paths_set,
                            clock=clock,
                            state=state,
                            reserve_budget=True,
                        )
                    except VtronError as exc:
                        state.blocked_requests += 1
                        state.record_network(
                            {
                                "method": next_method,
                                "url": strip_url_secrets(cur_url, scrubber=sanitizer.scrub_text),
                                "status": status,
                                "blocked": True,
                                "error_code": exc.error_code.value,
                            }
                        )
                        await route.abort("blockedbyclient")
                        return

                    state.record_network(
                        {
                            "method": cur_method,
                            "url": strip_url_secrets(cur_url, scrubber=sanitizer.scrub_text),
                            "status": status,
                            "resource_type": resource_type,
                            "blocked": False,
                        }
                    )
                    next_origin = _origin_tuple(validated_next)
                    if next_origin != orig_origin:
                        cur_headers = {
                            k: v
                            for k, v in cur_headers.items()
                            if k.lower() not in _SENSITIVE_REDIRECT_HEADERS
                        }
                        if status in {307, 308}:
                            cur_post_data = None
                            cleared_body = True
                    if cleared_body:
                        cur_headers = {
                            k: v
                            for k, v in cur_headers.items()
                            if k.lower()
                            not in {"content-length", "content-type", "transfer-encoding"}
                        }
                    cur_method = next_method
                    cur_url = validated_next
                    continue

                body_bytes = await resp.body()
                break

            if resp is None:
                await route.abort("failed")
                return

            if len(body_bytes) > max_bytes:
                state.blocked_requests += 1
                state.record_network(
                    {
                        "method": cur_method,
                        "url": strip_url_secrets(cur_url, scrubber=sanitizer.scrub_text),
                        "status": status,
                        "blocked": True,
                        "error_code": ErrorCode.RESPONSE_TOO_LARGE.value,
                    }
                )
                await route.abort("blockedbyclient")
                return

            content_type = headers_lower.get("content-type")
            if status >= 400:
                state.failed_network_count += 1
            if is_main_nav:
                state.last_resolved_doc_url = cur_url
                state.last_resolved_doc_status = status

            if resource_type in {"document", "xhr", "fetch"} and _is_api_like(
                resource_type, content_type, cur_url
            ):
                res_keys = extract_json_keys_only(body_bytes, sanitizer=sanitizer)
                state.record_api(
                    method=cur_method,
                    url=cur_url,
                    status=status,
                    content_type=content_type,
                    request_keys=req_keys if cur_method == method else [],
                    response_keys=res_keys,
                    observed_from_page_id=state.current_page_id,
                )

            state.record_network(
                {
                    "method": cur_method,
                    "url": strip_url_secrets(cur_url, scrubber=sanitizer.scrub_text),
                    "status": status,
                    "resource_type": resource_type,
                    "blocked": False,
                }
            )
            await route.fulfill(response=resp, body=body_bytes)
        except Exception:
            state.failed_network_count += 1
            await route.abort("failed")

    async def _handle_ws(ws_route: Any) -> None:
        ws_url = str(ws_route.url)
        try:
            ssrf_guard.validate_url(ws_url, require_registered_origin=True, allow_ws=True)
            if env_type == EnvironmentType.PROD:
                assert_prod_not_expired(
                    env_type=env_type,
                    prod_expires_at=prod_expires_at,
                    prod_revoked_at=prod_revoked_at,
                    clock=clock,
                )
                await ws_route.close(code=1008, reason="WebSocket blocked on read-only prod")
                state.blocked_requests += 1
                return
            ws_route.connect_to_server()
        except VtronError:
            state.blocked_requests += 1
            await ws_route.close(code=1008, reason="Blocked by SSRF policy")

    await context.route(re.compile(".*"), _handle_route)
    await context.route_web_socket(re.compile(".*"), _handle_ws)

    def _on_console(msg: Any) -> None:
        try:
            lvl = str(msg.type)
            raw_txt = str(msg.text)
            state.record_console(lvl, sanitizer.scrub_text(raw_txt))
        except Exception:
            pass

    def _attach_page_listeners(page: Any) -> None:
        page.on("console", _on_console)

    for existing_page in list(getattr(context, "pages", [])):
        _attach_page_listeners(existing_page)
    context.on("page", _attach_page_listeners)
    return limiter
