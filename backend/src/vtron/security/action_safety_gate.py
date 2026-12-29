"""Unified ActionSafetyGate and payload-bound single-use HITL approval tokens."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from vtron.clock import Clock, format_utc_iso
from vtron.db.models import ApprovalRequest
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import ApprovalRequestStatus, ApprovalRequestType, EnvironmentType
from vtron.security.prod_policy import assert_prod_not_expired
from vtron.security.ssrf_guard import SSRFGuard

_WRITE_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MAX_PROD_LOGIN_POSTS = 2

_BLOCKED_PAYMENT_HOSTS: tuple[str, ...] = (
    "stripe.com",
    "paypal.com",
    "adyen.com",
    "squareup.com",
    "square.com",
    "braintreepayments.com",
    "braintree-api.com",
    "razorpay.com",
    "checkout.com",
    "worldpay.com",
)

_BLOCKED_OUTBOUND_HOSTS: tuple[str, ...] = (
    "sendgrid.com",
    "sendgrid.net",
    "postmarkapp.com",
    "mailgun.net",
    "mailgun.org",
    "resend.com",
    "twilio.com",
    "vonage.com",
    "nexmo.com",
    "fcm.googleapis.com",
    "hooks.slack.com",
    "slack.com",
    "outlook.office.com",
    "webhook.office.com",
)

_BLOCKED_SES_RE = re.compile(r"(?i)^email(?:-fips)?\.[a-z0-9-]+\.amazonaws\.com$")

_PAYMENT_PATH_RE = re.compile(
    r"(?i)/(checkout/confirm|pay|purchase|refund|charge|transfer|wire|donate|billing/charge)"
    r"(?:/|$|\?)"
)

_DESTRUCTIVE_VERB_RE = re.compile(
    r"(?i)\b(delete\s+account|close\s+org(?:anization)?|purge\s+all|truncate\s+table|"
    r"drop\s+table|drop\s+database|wipe\s+(?:all|tenant|data|database)|"
    r"destroy\s+(?:account|org|tenant|workspace)|factory\s+reset|"
    r"terminate\s+(?:org|organization|account|tenant)|empty\s+trash)\b"
)

_DELETE_USERS_PATH_RE = re.compile(
    r"(?i)/(?:api/)?(?:users|accounts|orgs|organizations|tenants)(?:/|\?|$)"
)

_SIDE_EFFECT_GET_RE = re.compile(
    r"(?i)/(logout|signout|sign-out|unsubscribe|delete|remove|reset-password|cancel|"
    r"deactivate|purge|revoke|close-account|confirm|charge)(?:/|$|\?)"
)

_PAYMENT_INTENT_RE = re.compile(
    r"(?i)\b(confirm\s+payment|submit\s+payment|complete\s+purchase|pay\s+now|buy\s+now|"
    r"process\s+refund|charge\s+card|authorize\s+charge|send\s+wire|wire\s+transfer)\b"
)

_OUTBOUND_INTENT_RE = re.compile(
    r"(?i)\b(send\s+email|send\s+sms|broadcast\s+sms|send\s+push|post\s+to\s+slack|"
    r"trigger\s+webhook|fire\s+webhook)\b"
)


def compute_payload_sha256(payload: bytes | str | dict[str, object] | None) -> str:
    if payload is None:
        raw = b""
    elif isinstance(payload, bytes):
        raw = payload
    elif isinstance(payload, str):
        raw = payload.encode("utf-8")
    else:
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    return hashlib.sha256(raw).hexdigest()


def compute_approval_token_hash(
    *,
    raw_token: str,
    project_id: str,
    execution_run_id: str | None,
    test_case_id: str | None,
    action: str,
    canonical_url: str,
    method: str,
    payload_sha256: str,
    form_action: str | None,
) -> str:
    """Bind CSPRNG token + exact action payload tuple via canonical JSON-array SHA-256."""
    canonical = json.dumps(
        [
            raw_token,
            project_id,
            execution_run_id or "",
            test_case_id or "",
            action.strip().lower(),
            canonical_url,
            method.strip().upper(),
            payload_sha256,
            form_action or "",
        ],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _host_matches_suffix(host: str, suffixes: tuple[str, ...]) -> bool:
    hl = host.lower().rstrip(".")
    return any(hl == s or hl.endswith("." + s) for s in suffixes)


@dataclass(frozen=True, slots=True)
class ActionContext:
    project_id: str
    execution_run_id: str | None
    test_case_id: str | None
    action: str
    target_url: str
    method: str = "GET"
    intent_text: str = ""
    form_action: str | None = None
    payload_sha256: str = ""
    resource_type: str = "document"
    env_type: EnvironmentType = EnvironmentType.LOCAL
    prod_expires_at: str | None = None
    prod_revoked_at: str | None = None
    login_post_paths: frozenset[str] = frozenset()
    prod_login_posts_used: int = 0
    approval_request_id: str | None = None
    approval_token: str | None = None


@dataclass(frozen=True, slots=True)
class ActionGateDecision:
    allowed: bool
    requires_approval: bool
    canonical_url: str
    reason: str
    consumed_approval_id: str | None = None


class ActionSafetyGate:
    """Unified pre-action safety gate for clicks, Enter/Space, onchange, auto-save, and API."""

    def __init__(
        self,
        *,
        ssrf_guard: SSRFGuard,
        clock: Clock,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self._ssrf_guard = ssrf_guard
        self._clock = clock
        self._session_factory = session_factory

    def evaluate_and_consume(self, ctx: ActionContext) -> ActionGateDecision:
        """Enforce SSRF/default-deny 3rd-party, payment/email/destructive blocks, and prod policy.

        Raises VtronError with canonical error_code on hard blocks or invalid/replayed tokens.
        """
        # 1. Prod authorization expiry & revocation checked before EVERY action!
        assert_prod_not_expired(
            env_type=ctx.env_type,
            prod_expires_at=ctx.prod_expires_at,
            prod_revoked_at=ctx.prod_revoked_at,
            clock=self._clock,
        )

        # 2. Canonical URL & default-deny third-party egress check
        validated = self._ssrf_guard.validate_url(
            ctx.target_url,
            require_registered_origin=True,
            allow_ws=ctx.resource_type in {"ws", "wss", "websocket"},
        )
        host = (urlsplit(validated.url).hostname or "").lower()
        method = ctx.method.strip().upper()
        path = validated.path_and_query

        # Check form_action URL too when present
        canon_form_action: str | None = None
        if ctx.form_action:
            fa_validated = self._ssrf_guard.validate_url(
                ctx.form_action, require_registered_origin=True
            )
            canon_form_action = fa_validated.url
            fa_host = (urlsplit(canon_form_action).hostname or "").lower()
            if _host_matches_suffix(fa_host, _BLOCKED_PAYMENT_HOSTS):
                raise VtronError(
                    ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                    f"Blocked payment processor form action ({fa_host}).",
                    "Use a local/sandbox mock endpoint instead of a real payment gateway.",
                )
            if _host_matches_suffix(fa_host, _BLOCKED_OUTBOUND_HOSTS) or _BLOCKED_SES_RE.match(
                fa_host
            ):
                raise VtronError(
                    ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                    f"Blocked real outbound messaging form action ({fa_host}).",
                    "Configure a sandboxed sink instead of live email/SMS/webhook APIs.",
                )
            if _PAYMENT_PATH_RE.search(fa_validated.path_and_query):
                raise VtronError(
                    ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                    "Blocked payment/checkout-finalization form action.",
                    "Avoid submitting real charges or refunds during automated testing.",
                )

        # 3. Hard-blocked payment & outbound communication hosts globally
        if _host_matches_suffix(host, _BLOCKED_PAYMENT_HOSTS):
            raise VtronError(
                ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                f"Blocked outbound payment processor host: {host}.",
                "Route tests against a local mock payment provider only.",
            )
        if _host_matches_suffix(host, _BLOCKED_OUTBOUND_HOSTS) or _BLOCKED_SES_RE.match(host):
            raise VtronError(
                ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                f"Blocked outbound email/SMS/push/webhook host: {host}.",
                "Do not invoke live outbound messaging providers from automated tests.",
            )

        # 4. Hard-blocked destructive/payment/outbound path & verb patterns
        combined_text = f"{ctx.action} {ctx.intent_text}"
        if _PAYMENT_PATH_RE.search(path) or _PAYMENT_INTENT_RE.search(combined_text):
            raise VtronError(
                ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                "Blocked payment/billing finalization action.",
                "Real payments, purchases, and refunds are prohibited.",
            )
        if _OUTBOUND_INTENT_RE.search(combined_text):
            raise VtronError(
                ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                "Blocked outbound email/SMS/webhook trigger action.",
                "Use an isolated sandbox sink or skip external notifications.",
            )
        if _DESTRUCTIVE_VERB_RE.search(combined_text):
            raise VtronError(
                ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                "Blocked destructive account-deletion or tenant-wipe action.",
                "Destructive tenant/account wipe operations require manual execution.",
            )
        if method == "DELETE" and _DELETE_USERS_PATH_RE.search(path):
            raise VtronError(
                ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
                "Blocked DELETE against user/account/tenant collection.",
                "Account/tenant deletion is hard-blocked in automated execution.",
            )

        # 5. Production strictly read-only enforcement
        if ctx.env_type == EnvironmentType.PROD:
            if ctx.resource_type in {"ping", "beacon", "ws", "wss", "websocket"}:
                raise VtronError(
                    ErrorCode.PROD_READ_ONLY_BLOCKED,
                    f"Blocked {ctx.resource_type} mutation on production environment.",
                )
            if method in _WRITE_METHODS:
                route_path = urlsplit(validated.url).path or "/"
                if (
                    method == "POST"
                    and route_path in ctx.login_post_paths
                    and ctx.prod_login_posts_used < _MAX_PROD_LOGIN_POSTS
                ):
                    return ActionGateDecision(
                        allowed=True,
                        requires_approval=False,
                        canonical_url=validated.url,
                        reason="Allowlisted production login POST within cap.",
                    )
                raise VtronError(
                    ErrorCode.PROD_READ_ONLY_BLOCKED,
                    f"Blocked {method} request on read-only production environment.",
                    "Only GET/HEAD/OPTIONS (and allowlisted login POST <=2/run) allowed on prod.",
                )
            if method == "GET" and _SIDE_EFFECT_GET_RE.search(path):
                raise VtronError(
                    ErrorCode.PROD_READ_ONLY_BLOCKED,
                    "Blocked side-effecting GET request on production environment.",
                )

        # 6. Non-prod DELETE requires payload-bound single-use human approval token
        if method == "DELETE":
            consumed_id = self._require_and_consume_approval(
                ctx=ctx,
                canonical_url=validated.url,
                method=method,
                canon_form_action=canon_form_action,
            )
            return ActionGateDecision(
                allowed=True,
                requires_approval=True,
                canonical_url=validated.url,
                reason="Human approval token atomically consumed for DELETE request.",
                consumed_approval_id=consumed_id,
            )

        return ActionGateDecision(
            allowed=True,
            requires_approval=False,
            canonical_url=validated.url,
            reason="Action permitted by policy.",
        )

    def _require_and_consume_approval(
        self,
        *,
        ctx: ActionContext,
        canonical_url: str,
        method: str,
        canon_form_action: str | None,
    ) -> str:
        if (
            self._session_factory is None
            or not ctx.approval_request_id
            or not ctx.approval_token
        ):
            raise VtronError(
                ErrorCode.APPROVAL_TOKEN_INVALID,
                "Mutating/destructive action requires a human-approved single-use token.",
                "Create an approval_request, approve it as a human operator, and pass the token.",
            )
        token_hash = compute_approval_token_hash(
            raw_token=ctx.approval_token,
            project_id=ctx.project_id,
            execution_run_id=ctx.execution_run_id,
            test_case_id=ctx.test_case_id,
            action=ctx.action,
            canonical_url=canonical_url,
            method=method,
            payload_sha256=ctx.payload_sha256,
            form_action=canon_form_action,
        )
        return consume_approval_token_atomic(
            self._session_factory,
            project_id=ctx.project_id,
            request_id=ctx.approval_request_id,
            expected_token_hash=token_hash,
            now_iso=self._clock.now_iso(),
        )


def create_bound_approval_request(
    session: Session,
    *,
    request_id: str,
    project_id: str,
    execution_run_id: str | None,
    job_id: str | None,
    request_type: ApprovalRequestType,
    requested_by_agent: str,
    summary: str,
    action_payload_redacted: dict[str, object],
    risk_reason: str,
    clock: Clock,
    ttl_seconds: int = 900,
) -> ApprovalRequest:
    expires_at = format_utc_iso(clock.now() + timedelta(seconds=max(60, min(ttl_seconds, 3600))))
    row = ApprovalRequest(
        id=request_id,
        project_id=project_id,
        execution_run_id=execution_run_id,
        job_id=job_id,
        request_type=request_type.value,
        requested_by_agent=requested_by_agent,
        summary=summary[:500],
        action_payload_redacted_json=json.dumps(
            action_payload_redacted, sort_keys=True, separators=(",", ":")
        ),
        risk_reason=risk_reason[:500],
        status=ApprovalRequestStatus.PENDING.value,
        single_use_token_hash=None,
        decided_by=None,
        decided_at=None,
        expires_at=expires_at,
    )
    session.add(row)
    session.flush()
    return row


def issue_approval_token_on_human_decision(
    session: Session,
    *,
    row: ApprovalRequest,
    decision: str,
    decided_by: str,
    clock: Clock,
) -> str | None:
    """Apply a human operator decision and issue a payload-bound single-use token if approved."""
    actor = decided_by.strip()
    if not actor or actor.lower().startswith("agent:") or actor.lower() == "system":
        raise VtronError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            "Approval decisions require a human operator identity.",
        )
    if row.status not in {
        ApprovalRequestStatus.PENDING.value,
        ApprovalRequestStatus.APPROVED.value,
    }:
        raise VtronError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            f"Approval request is already finalized ({row.status}).",
        )
    if decision == "revoked":
        row.status = ApprovalRequestStatus.REVOKED.value
        row.decided_by = actor
        row.decided_at = clock.now_iso()
        row.single_use_token_hash = None
        return None
    if decision == "denied":
        row.status = ApprovalRequestStatus.DENIED.value
        row.decided_by = actor
        row.decided_at = clock.now_iso()
        row.single_use_token_hash = None
        return None

    # Approved: bind CSPRNG token to exact redacted action payload fields
    if row.expires_at <= clock.now_iso():
        row.status = ApprovalRequestStatus.EXPIRED.value
        raise VtronError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            "Approval request has expired.",
        )
    payload = json.loads(row.action_payload_redacted_json)
    raw_token = secrets.token_urlsafe(32)
    row.single_use_token_hash = compute_approval_token_hash(
        raw_token=raw_token,
        project_id=row.project_id,
        execution_run_id=row.execution_run_id,
        test_case_id=str(payload.get("test_case_id") or "") or None,
        action=str(payload.get("action") or ""),
        canonical_url=str(payload.get("canonical_url") or ""),
        method=str(payload.get("method") or "GET"),
        payload_sha256=str(payload.get("payload_sha256") or ""),
        form_action=str(payload.get("form_action") or "") or None,
    )
    row.status = ApprovalRequestStatus.APPROVED.value
    row.decided_by = actor
    row.decided_at = clock.now_iso()
    return raw_token


def consume_approval_token_atomic(
    session_factory: sessionmaker[Session],
    *,
    project_id: str,
    request_id: str,
    expected_token_hash: str,
    now_iso: str,
) -> str:
    """Atomically consume a human-approved, unexpired, payload-bound single-use token."""
    with session_factory() as session:
        result = session.execute(
            text(
                "UPDATE approval_requests "
                "SET status = 'consumed' "
                "WHERE id = :id "
                "AND project_id = :project_id "
                "AND single_use_token_hash = :token_hash "
                "AND status = 'approved' "
                "AND decided_by IS NOT NULL "
                "AND expires_at > :now_iso "
                "RETURNING id"
            ),
            {
                "id": request_id,
                "project_id": project_id,
                "token_hash": expected_token_hash,
                "now_iso": now_iso,
            },
        ).fetchone()
        session.commit()
    if result is None:
        raise VtronError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            "Approval token is missing, unapproved, expired, revoked, replayed, "
            "or does not match the exact action payload.",
            "Obtain a fresh human-approved single-use token bound to this exact action.",
        )
    return str(result[0])
