"""Hardened magic-byte artifact serving endpoint."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.db import repos
from vtron.schemas.api import validate_uuid4
from vtron.security.artifact_store import detect_safe_raster_mime

router = APIRouter(tags=["artifacts"], dependencies=[Depends(require_auth)])


@router.get("/api/projects/{project_id}/artifacts/{artifact_id}")
def get_artifact(
    project_id: str,
    artifact_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> Response:
    safe_project_id = parse_project_uuid(project_id)
    try:
        safe_artifact_id = validate_uuid4(artifact_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid artifact_id UUIDv4.") from exc

    with container.session_factory() as session:
        record = repos.get_artifact(session, safe_project_id, safe_artifact_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Artifact not found.")

    raw = container.artifact_store.read_bytes(
        safe_project_id,
        record.storage_path,
        expected_sha256=record.sha256_hash,
        expected_byte_size=record.byte_size,
    )
    safe_raster_mime = detect_safe_raster_mime(raw)

    # Serve ONLY magic-byte-verified raster images (png/jpeg/webp) inline!
    if safe_raster_mime is not None:
        return Response(
            content=raw,
            media_type=safe_raster_mime,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox; frame-ancestors 'none'",
            },
        )

    filename = record.storage_path.rsplit("/", 1)[-1]
    encoded = quote(filename, safe="")
    return Response(
        content=raw,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"artifact.bin\"; filename*=UTF-8''{encoded}"
            ),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'none'",
        },
    )
