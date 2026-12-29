"""Live SSE streaming routes authenticated STRICTLY via HttpOnly SameSite=Strict cookie."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from vtron.api.deps import AppContainer, get_container, parse_project_uuid
from vtron.security.middleware import FORBIDDEN_QUERY_TOKEN_KEYS, SESSION_COOKIE_NAME

router = APIRouter(tags=["stream"])


def require_sse_cookie_auth(
    request: Request,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> None:
    """SSE MUST authenticate via HttpOnly cookie ONLY — never query-string tokens!"""
    lowered_keys = {k.lower() for k in request.query_params.keys()}
    if lowered_keys & FORBIDDEN_QUERY_TOKEN_KEYS:
        raise HTTPException(
            status_code=401,
            detail={
                "error_code": "APPROVAL_TOKEN_INVALID",
                "message": "Query-string tokens are forbidden on SSE streams.",
                "retryable": False,
                "suggested_next_action": "Authenticate via POST /api/auth/session cookie first.",
            },
        )
    session_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if container.session_store.lookup_csrf(session_cookie) is None:
        raise HTTPException(
            status_code=401,
            detail={
                "error_code": "APPROVAL_TOKEN_INVALID",
                "message": "SSE requires a valid HttpOnly session cookie.",
                "retryable": False,
                "suggested_next_action": "Sign in via POST /api/auth/session to establish cookie.",
            },
        )


def _sse_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }


@router.get("/api/projects/{project_id}/stream", dependencies=[Depends(require_sse_cookie_auth)])
async def stream_project_events(
    project_id: str,
    request: Request,
    max_events: int | None = Query(default=None, ge=1, le=10000),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> StreamingResponse:
    safe_id = parse_project_uuid(project_id)
    container.sse_hub.check_subscriber_capacity()
    last_event_id = request.headers.get("last-event-id")
    gen = container.sse_hub.subscribe(
        project_id=safe_id,
        last_event_id=last_event_id,
        max_events=max_events,
    )
    return StreamingResponse(gen, media_type="text/event-stream", headers=_sse_headers())


@router.get("/api/stream", dependencies=[Depends(require_sse_cookie_auth)])
async def stream_global_events(
    request: Request,
    max_events: int | None = Query(default=None, ge=1, le=10000),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> StreamingResponse:
    container.sse_hub.check_subscriber_capacity()
    last_event_id = request.headers.get("last-event-id")
    gen = container.sse_hub.subscribe(
        project_id=None,
        last_event_id=last_event_id,
        max_events=max_events,
    )
    return StreamingResponse(gen, media_type="text/event-stream", headers=_sse_headers())
