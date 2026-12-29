"""Production authorization, TTL (<= 7d), and self-signed TLS policy enforcement."""

from __future__ import annotations

from datetime import timedelta

from vtron.clock import Clock, format_utc_iso, parse_utc_iso
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.api import ProdAuthorizationInput
from vtron.schemas.enums import EnvironmentType

MAX_PROD_TTL = timedelta(days=7)
PROD_DEFAULT_RPS = 1.0
DEFAULT_NON_PROD_RPS = 10.0


def validate_environment_policy(
    *,
    env_type: EnvironmentType,
    allow_self_signed_tls: bool,
    prod_authorization: ProdAuthorizationInput | None,
    clock: Clock,
    base_url: str | None = None,
    requested_rps: float | None = None,
    requested_max_pages: int | None = None,
    requested_max_steps: int | None = None,
) -> tuple[float, int, int, str | None, str | None, str | None, str | None]:
    """Validate env security invariants and return normalized policy fields."""
    if allow_self_signed_tls and env_type not in {EnvironmentType.LOCAL, EnvironmentType.DEV}:
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            "Self-signed TLS override is permitted only for 'local' or 'dev' environments.",
            "Disable allow_self_signed_tls or switch env_type to 'local'/'dev'.",
            retryable=False,
        )

    if env_type == EnvironmentType.PROD:
        if base_url is not None and not base_url.lower().startswith("https://"):
            raise VtronError(
                ErrorCode.SCHEME_DOWNGRADE_BLOCKED,
                "Production environments strictly require https:// URLs.",
                "Switch the production base_url to https://.",
            )
        if prod_authorization is None:
            raise VtronError(
                ErrorCode.PROD_READ_ONLY_BLOCKED,
                "Production environments require explicit typed authorization and expiry.",
                "Provide prod_authorization with authorized_by, statement, and <=7d expires_at.",
            )
        now_dt = clock.now()
        try:
            expires_dt = parse_utc_iso(prod_authorization.expires_at)
        except ValueError as exc:
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                f"Invalid prod_expires_at UTC timestamp: {exc}",
                "Supply a strict ISO-8601 UTC timestamp (e.g. 2026-12-31T00:00:00Z).",
                retryable=False,
            ) from exc
        if expires_dt <= now_dt:
            raise VtronError(
                ErrorCode.PROD_AUTH_EXPIRED,
                "Production authorization expiry must be in the future.",
                "Set prod_expires_at to a UTC timestamp between now and 7 days ahead.",
            )
        if expires_dt - now_dt > MAX_PROD_TTL:
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                "Production authorization TTL cannot exceed 7 days.",
                "Set prod_expires_at to at most 7 days from current UTC time.",
                retryable=False,
            )
        rps = min(requested_rps, PROD_DEFAULT_RPS) if requested_rps else PROD_DEFAULT_RPS
        max_pages = min(requested_max_pages, 15) if requested_max_pages else 15
        max_steps = min(requested_max_steps, 10) if requested_max_steps else 10
        return (
            rps,
            max_pages,
            max_steps,
            prod_authorization.authorized_by.strip(),
            prod_authorization.authorization_statement.strip(),
            format_utc_iso(now_dt),
            format_utc_iso(expires_dt),
        )

    rps = requested_rps if requested_rps else DEFAULT_NON_PROD_RPS
    max_pages = requested_max_pages if requested_max_pages else 60
    max_steps = requested_max_steps if requested_max_steps else 25
    return (rps, max_pages, max_steps, None, None, None, None)


def assert_prod_not_expired(
    *,
    env_type: EnvironmentType,
    prod_expires_at: str | None,
    prod_revoked_at: str | None,
    clock: Clock,
) -> None:
    """Fail closed if a prod environment's authorization is revoked or expired."""
    if env_type != EnvironmentType.PROD:
        return
    if prod_revoked_at is not None:
        raise VtronError(
            ErrorCode.PROD_AUTH_EXPIRED,
            "Production authorization has been revoked.",
            "Re-authorize the production environment with a fresh <=7d statement.",
        )
    if not prod_expires_at:
        raise VtronError(
            ErrorCode.PROD_AUTH_EXPIRED,
            "Production authorization is missing an expiry timestamp.",
            "Re-authorize the production environment before probing.",
        )
    if parse_utc_iso(prod_expires_at) <= clock.now():
        raise VtronError(
            ErrorCode.PROD_AUTH_EXPIRED,
            "Production authorization has expired.",
            "Renew prod_expires_at (max 7 days) before probing again.",
        )
