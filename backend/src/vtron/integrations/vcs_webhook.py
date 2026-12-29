"""Phase 10 VCS/CI webhook seam: single-blob AESGCM, HMAC-SHA256, replay window, HTTPS SSRF."""

from __future__ import annotations

import hashlib
import hmac
import time

from vtron.errors import ErrorCode, VtronError
from vtron.security.ssrf_guard import SSRFGuard

MAX_WEBHOOK_REPLAY_SECONDS = 300


def sign_webhook_payload(*, secret: str, timestamp: int, raw_body: bytes) -> str:
    msg = f"{timestamp}.".encode() + raw_body
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_inbound_webhook(
    *,
    secret: str,
    timestamp_header: str,
    signature_header: str,
    raw_body: bytes,
    now_epoch_s: float | None = None,
    max_replay_s: int = MAX_WEBHOOK_REPLAY_SECONDS,
) -> bool:
    """Verify HMAC-SHA256 webhook signature using compare_digest & <=300s replay window."""
    try:
        ts = int(timestamp_header.strip())
    except (ValueError, AttributeError) as exc:
        raise VtronError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            "Invalid webhook timestamp header.",
            retryable=False,
        ) from exc

    now_val = now_epoch_s if now_epoch_s is not None else time.time()
    if abs(now_val - ts) > max_replay_s:
        raise VtronError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            f"Webhook timestamp outside {max_replay_s}s replay window.",
            retryable=False,
        )

    expected = sign_webhook_payload(secret=secret, timestamp=ts, raw_body=raw_body)
    provided = signature_header.strip().removeprefix("sha256=").lower()
    if not hmac.compare_digest(expected.lower(), provided):
        raise VtronError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            "Webhook HMAC-SHA256 signature verification failed.",
            retryable=False,
        )
    return True


def validate_outbound_webhook_url(raw_url: str, *, ssrf_guard: SSRFGuard) -> str:
    """Enforce HTTPS-only SSRF-guarded webhook target URL."""
    target = ssrf_guard.validate_url(raw_url, require_registered_origin=False)
    if target.scheme != "https":
        raise VtronError(
            ErrorCode.SCHEME_DOWNGRADE_BLOCKED,
            "Outbound VCS webhooks strictly require https:// URLs.",
            retryable=False,
        )
    return target.url
