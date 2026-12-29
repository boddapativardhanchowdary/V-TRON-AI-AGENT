"""Minimal unauthenticated liveness endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from vtron.schemas.api import HealthResponse

router = APIRouter(tags=["system"])


@router.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Return minimal liveness status without leaking versions, paths, or secrets."""
    return HealthResponse(status="ok")
