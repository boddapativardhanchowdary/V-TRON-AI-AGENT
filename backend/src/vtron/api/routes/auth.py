"""Single-operator local revocable session authentication routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from vtron.api.deps import AppContainer, get_container
from vtron.schemas.api import AuthSessionRequest, AuthSessionResponse
from vtron.schemas.enums import AuditDecision
from vtron.security.middleware import (
    SESSION_COOKIE_NAME,
    clear_session_cookies,
    set_session_cookies,
    verify_admin_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/session", response_model=AuthSessionResponse)
def create_session(
    body: AuthSessionRequest,
    response: Response,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> AuthSessionResponse:
    if not container.session_store.allow_login_attempt():
        raise HTTPException(
            status_code=429,
            detail={
                "error_code": "RATE_LIMIT_EXCEEDED",
                "message": "Too many authentication attempts. Try again shortly.",
                "retryable": True,
                "suggested_next_action": "Wait 60 seconds before retrying sign-in.",
            },
        )
    expected = container.settings.admin_token.get_secret_value()
    if not verify_admin_token(body.admin_token, expected):
        container.audit.append(
            project_id=None,
            actor="user",
            event_type="auth.session_denied",
            decision=AuditDecision.DENY,
        )
        raise HTTPException(
            status_code=401,
            detail={
                "error_code": "APPROVAL_TOKEN_INVALID",
                "message": "Invalid admin token.",
                "retryable": False,
                "suggested_next_action": "Provide the valid VTRON_ADMIN_TOKEN value.",
            },
        )
    session_id, csrf_token = container.session_store.create()
    set_session_cookies(
        response,
        session_id,
        csrf_token,
        secure=container.settings.cookie_secure,
    )
    container.audit.append(
        project_id=None,
        actor="user",
        event_type="auth.session_created",
        decision=AuditDecision.ALLOW,
    )
    return AuthSessionResponse(authenticated=True, csrf_token=csrf_token)


@router.get("/me", response_model=AuthSessionResponse)
def get_session_me(
    request: Request,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> AuthSessionResponse:
    csrf = container.session_store.lookup_csrf(request.cookies.get(SESSION_COOKIE_NAME))
    if csrf is None:
        raise HTTPException(
            status_code=401,
            detail={
                "error_code": "APPROVAL_TOKEN_INVALID",
                "message": "Not authenticated.",
                "retryable": False,
                "suggested_next_action": "Sign in via POST /api/auth/session.",
            },
        )
    return AuthSessionResponse(authenticated=True, csrf_token=csrf)


@router.delete("/session")
def delete_session(
    request: Request,
    response: Response,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> dict[str, bool]:
    was_active = container.session_store.revoke(request.cookies.get(SESSION_COOKIE_NAME))
    clear_session_cookies(response)
    if was_active:
        container.audit.append(
            project_id=None,
            actor="user",
            event_type="auth.session_cleared",
            decision=AuditDecision.INFO,
        )
    return {"authenticated": False}
