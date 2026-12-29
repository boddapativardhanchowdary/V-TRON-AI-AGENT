"""FastAPI ASGI security middleware: Host allowlist, Origin/CSRF, revocable sessions ([PY-08])."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

SESSION_COOKIE_NAME = "vtron_session"
CSRF_COOKIE_NAME = "vtron_csrf"
CSRF_HEADER_NAME = "x-vtron-csrf"
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
FORBIDDEN_QUERY_TOKEN_KEYS = frozenset(
    {
        "token",
        "access_token",
        "api_key",
        "admin_token",
        "auth",
        "jwt",
        "session",
        "csrf",
        "secret",
        "key",
    }
)
SESSION_TTL_SECONDS = 12 * 3600
MAX_SESSIONS = 32
LOGIN_RATE_LIMIT = 15
LOGIN_WINDOW_SECONDS = 60.0

SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"content-security-policy", b"frame-ancestors 'none'"),
    (b"cache-control", b"no-store"),
)


def _hash_session_id(raw_session_id: str) -> str:
    return hashlib.sha256(raw_session_id.encode("utf-8")).hexdigest()


def verify_admin_token(candidate: str, expected: str) -> bool:
    return hmac.compare_digest(
        candidate.encode("utf-8"),
        expected.encode("utf-8"),
    )


class SessionStore:
    """In-memory revocable opaque session store bound to per-session CSRF tokens."""

    def __init__(
        self,
        *,
        ttl_s: float = SESSION_TTL_SECONDS,
        max_sessions: int = MAX_SESSIONS,
    ) -> None:
        self._ttl_s = ttl_s
        self._max_sessions = max_sessions
        # key: sha256(session_id) -> (csrf_token, expires_at_monotonic)
        self._sessions: dict[str, tuple[str, float]] = {}
        self._login_attempts: deque[float] = deque()

    def _prune(self, now: float) -> None:
        expired = [k for k, (_csrf, exp) in self._sessions.items() if exp <= now]
        for k in expired:
            del self._sessions[k]

    def allow_login_attempt(self) -> bool:
        now = time.monotonic()
        cutoff = now - LOGIN_WINDOW_SECONDS
        while self._login_attempts and self._login_attempts[0] < cutoff:
            self._login_attempts.popleft()
        if len(self._login_attempts) >= LOGIN_RATE_LIMIT:
            return False
        self._login_attempts.append(now)
        return True

    def create(self) -> tuple[str, str]:
        now = time.monotonic()
        self._prune(now)
        while len(self._sessions) >= self._max_sessions:
            oldest = next(iter(self._sessions))
            del self._sessions[oldest]
        raw_id = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        self._sessions[_hash_session_id(raw_id)] = (csrf, now + self._ttl_s)
        return raw_id, csrf

    def lookup_csrf(self, raw_session_id: str | None) -> str | None:
        if not raw_session_id:
            return None
        now = time.monotonic()
        self._prune(now)
        digest = _hash_session_id(raw_session_id)
        for stored_digest, (csrf, exp) in self._sessions.items():
            if hmac.compare_digest(stored_digest, digest) and exp > now:
                return csrf
        return None

    def verify_csrf(self, raw_session_id: str | None, candidate_csrf: str | None) -> bool:
        if not raw_session_id or not candidate_csrf:
            return False
        expected_csrf = self.lookup_csrf(raw_session_id)
        if not expected_csrf:
            return False
        return hmac.compare_digest(
            candidate_csrf.encode("utf-8"),
            expected_csrf.encode("utf-8"),
        )

    def revoke(self, raw_session_id: str | None) -> bool:
        if not raw_session_id:
            return False
        digest = _hash_session_id(raw_session_id)
        return self._sessions.pop(digest, None) is not None


def _get_header(scope: Scope, target_name: bytes) -> str | None:
    for name, value in scope.get("headers", []):
        if name.lower() == target_name:
            return bytes(value).decode("latin-1")
    return None


def _parse_cookies(cookie_header: str | None) -> dict[str, str]:
    cookies: dict[str, str] = {}
    if not cookie_header:
        return cookies
    for item in cookie_header.split(";"):
        if "=" in item:
            k, v = item.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


class VtronSecurityMiddleware:
    """Enforces Host allowlist, security headers, and Origin+CSRF on cookie mutations."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_hosts: frozenset[str],
        allowed_origins: frozenset[str],
        session_store: SessionStore,
    ) -> None:
        self.app = app
        self._allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
        self._allowed_origins = frozenset(o.rstrip("/").lower() for o in allowed_origins)
        self._session_store = session_store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET").upper()
        host_header = (_get_header(scope, b"host") or "").strip().lower()

        async def _send_with_headers(message: dict[str, object]) -> None:
            if message["type"] == "http.response.start":
                raw_obj = message.get("headers", [])
                raw_headers: list[tuple[bytes, bytes]] = (
                    list(raw_obj) if isinstance(raw_obj, list | tuple) else []
                )
                existing_names = {k.lower() for k, _v in raw_headers}
                for h_name, h_val in SECURITY_HEADERS:
                    if h_name not in existing_names:
                        raw_headers.append((h_name, h_val))
                message["headers"] = raw_headers
            await send(message)

        # Strict Host allowlist (prevents DNS rebinding against local dashboard API)
        if host_header not in self._allowed_hosts:
            resp = JSONResponse(
                status_code=403,
                content={"error_code": "SSRF_BLOCKED", "message": "Forbidden Host header."},
            )
            await resp(scope, receive, _send_with_headers)  # type: ignore[arg-type]
            return

        # Health endpoint stays unauthenticated & minimal
        if path == "/api/health" and method == "GET":
            await self.app(scope, receive, _send_with_headers)  # type: ignore[arg-type]
            return

        auth_header = (_get_header(scope, b"authorization") or "").strip()
        has_bearer = auth_header.lower().startswith("bearer ")
        cookies = _parse_cookies(_get_header(scope, b"cookie"))
        session_cookie = cookies.get(SESSION_COOKIE_NAME)
        has_session_cookie = session_cookie is not None
        origin_header = _get_header(scope, b"origin")

        if origin_header is not None:
            if origin_header.rstrip("/").lower() not in self._allowed_origins:
                resp = JSONResponse(
                    status_code=403,
                    content={
                        "error_code": "APPROVAL_TOKEN_INVALID",
                        "message": "Forbidden Origin.",
                    },
                )
                await resp(scope, receive, _send_with_headers)  # type: ignore[arg-type]
                return

        if path.startswith("/api/") and path != "/api/auth/session" and method in MUTATING_METHODS:
            # Cookie-authenticated mutations strictly require Origin AND session-bound X-Vtron-CSRF
            if has_session_cookie and not has_bearer:
                if origin_header is None:
                    resp = JSONResponse(
                        status_code=403,
                        content={
                            "error_code": "APPROVAL_TOKEN_INVALID",
                            "message": "Origin header required for cookie-authenticated mutations.",
                        },
                    )
                    await resp(scope, receive, _send_with_headers)  # type: ignore[arg-type]
                    return
                csrf_header = _get_header(scope, CSRF_HEADER_NAME.encode("ascii")) or ""
                if not self._session_store.verify_csrf(session_cookie, csrf_header):
                    resp = JSONResponse(
                        status_code=403,
                        content={
                            "error_code": "APPROVAL_TOKEN_INVALID",
                            "message": "Missing or invalid X-Vtron-CSRF token.",
                        },
                    )
                    await resp(scope, receive, _send_with_headers)  # type: ignore[arg-type]
                    return

        await self.app(scope, receive, _send_with_headers)  # type: ignore[arg-type]


def authenticate_request(
    request: Request,
    admin_token: str,
    session_store: SessionStore,
) -> str:
    """Authenticate via Authorization Bearer token OR revocable HttpOnly session cookie."""
    lowered_keys = {k.lower() for k in request.query_params.keys()}
    if lowered_keys & FORBIDDEN_QUERY_TOKEN_KEYS:
        return ""
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
        if verify_admin_token(candidate, admin_token):
            return "bearer"
        return ""
    session_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if session_store.lookup_csrf(session_cookie) is not None:
        return "cookie"
    return ""


def set_session_cookies(
    response: Response,
    session_id: str,
    csrf_token: str,
    *,
    secure: bool = False,
) -> None:
    """Attach opaque HttpOnly SameSite=Strict Path=/api session cookie + readable CSRF cookie."""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        httponly=True,
        samesite="strict",
        path="/api",
        secure=secure,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite="strict",
        path="/api",
        secure=secure,
    )


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/api")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/api")


Handler = Callable[[Request], Awaitable[Response]]
