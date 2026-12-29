"""Canonical error codes and structured recoverable error contracts."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ErrorCode(StrEnum):
    """The 26 canonical error codes defined in docs/functional-modules.md §3.1."""

    SSRF_BLOCKED = "SSRF_BLOCKED"
    SCHEME_DOWNGRADE_BLOCKED = "SCHEME_DOWNGRADE_BLOCKED"
    ENV_UNREACHABLE = "ENV_UNREACHABLE"
    AUTH_WALL_DETECTED = "AUTH_WALL_DETECTED"
    CREDENTIAL_ORIGIN_MISMATCH = "CREDENTIAL_ORIGIN_MISMATCH"
    PROD_READ_ONLY_BLOCKED = "PROD_READ_ONLY_BLOCKED"
    PROD_AUTH_EXPIRED = "PROD_AUTH_EXPIRED"
    DESTRUCTIVE_ACTION_BLOCKED = "DESTRUCTIVE_ACTION_BLOCKED"
    UNAPPROVED_TEST_CASE = "UNAPPROVED_TEST_CASE"
    STALE_TEST_APPROVAL = "STALE_TEST_APPROVAL"
    APPROVAL_TOKEN_INVALID = "APPROVAL_TOKEN_INVALID"
    ASSERTION_REQUIRED_FOR_PASS = "ASSERTION_REQUIRED_FOR_PASS"
    EVIDENCE_REQUIRED_FOR_BUG = "EVIDENCE_REQUIRED_FOR_BUG"
    REPRO_REQUIRED_FOR_CONFIRMED = "REPRO_REQUIRED_FOR_CONFIRMED"
    DB_QUERY_FORBIDDEN = "DB_QUERY_FORBIDDEN"
    DB_PATH_FORBIDDEN = "DB_PATH_FORBIDDEN"
    PROMPT_INJECTION_DETECTED = "PROMPT_INJECTION_DETECTED"
    UPLOAD_FIXTURE_INVALID = "UPLOAD_FIXTURE_INVALID"
    ARTIFACT_PATH_INVALID = "ARTIFACT_PATH_INVALID"
    DISK_QUOTA_EXCEEDED = "DISK_QUOTA_EXCEEDED"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    RESPONSE_TOO_LARGE = "RESPONSE_TOO_LARGE"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    UNKNOWN_MODEL_PRICING = "UNKNOWN_MODEL_PRICING"
    SCHEMA_VALIDATION_FAILED = "SCHEMA_VALIDATION_FAILED"
    CASSETTE_MISS = "CASSETTE_MISS"


RETRYABLE_ERROR_CODES: frozenset[ErrorCode] = frozenset(
    {
        ErrorCode.ENV_UNREACHABLE,
        ErrorCode.RATE_LIMIT_EXCEEDED,
        ErrorCode.SCHEMA_VALIDATION_FAILED,
    }
)

ERROR_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.SSRF_BLOCKED: 400,
    ErrorCode.SCHEME_DOWNGRADE_BLOCKED: 400,
    ErrorCode.ENV_UNREACHABLE: 502,
    ErrorCode.AUTH_WALL_DETECTED: 401,
    ErrorCode.CREDENTIAL_ORIGIN_MISMATCH: 400,
    ErrorCode.PROD_READ_ONLY_BLOCKED: 403,
    ErrorCode.PROD_AUTH_EXPIRED: 403,
    ErrorCode.DESTRUCTIVE_ACTION_BLOCKED: 403,
    ErrorCode.UNAPPROVED_TEST_CASE: 403,
    ErrorCode.STALE_TEST_APPROVAL: 409,
    ErrorCode.APPROVAL_TOKEN_INVALID: 403,
    ErrorCode.ASSERTION_REQUIRED_FOR_PASS: 422,
    ErrorCode.EVIDENCE_REQUIRED_FOR_BUG: 422,
    ErrorCode.REPRO_REQUIRED_FOR_CONFIRMED: 422,
    ErrorCode.DB_QUERY_FORBIDDEN: 403,
    ErrorCode.DB_PATH_FORBIDDEN: 403,
    ErrorCode.PROMPT_INJECTION_DETECTED: 422,
    ErrorCode.UPLOAD_FIXTURE_INVALID: 400,
    ErrorCode.ARTIFACT_PATH_INVALID: 400,
    ErrorCode.DISK_QUOTA_EXCEEDED: 507,
    ErrorCode.RATE_LIMIT_EXCEEDED: 429,
    ErrorCode.RESPONSE_TOO_LARGE: 413,
    ErrorCode.BUDGET_EXHAUSTED: 429,
    ErrorCode.UNKNOWN_MODEL_PRICING: 400,
    ErrorCode.SCHEMA_VALIDATION_FAILED: 422,
    ErrorCode.CASSETTE_MISS: 500,
}


class ErrorPayload(BaseModel):
    """Structured model- and UI-readable error payload."""

    model_config = ConfigDict(extra="forbid")

    error_code: ErrorCode
    message: str
    retryable: bool
    suggested_next_action: str


class VtronError(Exception):
    """Domain exception carrying a canonical error code and recovery hint."""

    def __init__(
        self,
        error_code: ErrorCode,
        message: str,
        suggested_next_action: str = "Inspect the error details and retry after resolving.",
        *,
        retryable: bool | None = None,
        http_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.retryable = (
            retryable if retryable is not None else error_code in RETRYABLE_ERROR_CODES
        )
        self.suggested_next_action = suggested_next_action
        self.http_status = (
            http_status if http_status is not None else ERROR_HTTP_STATUS.get(error_code, 400)
        )

    def to_payload(self) -> ErrorPayload:
        return ErrorPayload(
            error_code=self.error_code,
            message=self.message,
            retryable=self.retryable,
            suggested_next_action=self.suggested_next_action,
        )
