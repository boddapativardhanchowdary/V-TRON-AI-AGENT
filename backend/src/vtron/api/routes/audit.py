"""Immutable audit verification, listing, and tip-hash anchor routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.db import repos
from vtron.schemas.api import AuditAnchorResponse, AuditEventResponse, AuditVerifyResponse
from vtron.schemas.enums import AuditDecision

router = APIRouter(prefix="/api/audit", tags=["audit"], dependencies=[Depends(require_auth)])


@router.get("", response_model=list[AuditEventResponse])
def list_events(
    project_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[AuditEventResponse]:
    safe_project_id = parse_project_uuid(project_id) if project_id is not None else None
    with container.session_factory() as session:
        rows = repos.list_audit_events(session, project_id=safe_project_id, limit=limit)
    return [
        AuditEventResponse(
            seq=r.seq,
            id=r.id,
            project_id=r.project_id,
            actor=r.actor,
            event_type=r.event_type,
            target_ref=r.target_ref,
            decision=AuditDecision(r.decision),
            metadata_redacted_json=r.metadata_redacted_json,
            created_at=r.created_at,
            prev_hash=r.prev_hash,
            event_hash=r.event_hash,
        )
        for r in rows
    ]


@router.get("/verify", response_model=AuditVerifyResponse)
def verify_audit_chain(
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> AuditVerifyResponse:
    res = container.audit.verify_chain()
    return AuditVerifyResponse(
        valid=res.valid,
        total_events=res.total_events,
        checked_events=res.checked_events,
        first_bad_seq=res.first_bad_seq,
        reason=res.reason,
        tip_hash=res.tip_hash,
    )


@router.get("/anchor", response_model=AuditAnchorResponse)
def export_audit_anchor(
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> AuditAnchorResponse:
    anchor = container.audit.export_anchor()
    return AuditAnchorResponse(
        tip_seq=anchor.tip_seq,
        tip_hash=anchor.tip_hash,
        total_events=anchor.total_events,
        exported_at=anchor.exported_at,
    )
