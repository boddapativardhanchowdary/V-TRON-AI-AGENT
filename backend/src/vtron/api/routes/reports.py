"""Phase 9 REST routes: report generation, detail JSON, hardened PDF & XLSX downloads."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from vtron.api.deps import AppContainer, get_container, parse_project_uuid, require_auth
from vtron.reports.xlsx_exporter import build_rfc5987_content_disposition
from vtron.schemas.wave2 import (
    GenerateReportRequest,
    ReportArtifactDetailResponse,
    ReportArtifactSummaryResponse,
)

router = APIRouter(
    prefix="/api/projects/{project_id}/reports",
    tags=["reports"],
    dependencies=[Depends(require_auth)],
)


@router.post("/generate", response_model=ReportArtifactDetailResponse, status_code=201)
async def generate_report(
    project_id: str,
    body: GenerateReportRequest | None = None,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ReportArtifactDetailResponse:
    safe_id = parse_project_uuid(project_id)
    req = body if body is not None else GenerateReportRequest()
    return await container.report_service.generate_report(safe_id, req)


@router.get("", response_model=list[ReportArtifactSummaryResponse])
def list_reports(
    project_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> list[ReportArtifactSummaryResponse]:
    safe_id = parse_project_uuid(project_id)
    return container.report_service.list_reports(safe_id)


@router.get("/{report_id}", response_model=ReportArtifactDetailResponse)
def get_report(
    project_id: str,
    report_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> ReportArtifactDetailResponse:
    safe_proj = parse_project_uuid(project_id)
    safe_rep = parse_project_uuid(report_id)
    return container.report_service.get_report_detail(safe_proj, safe_rep)


@router.get("/{report_id}/export/pdf")
def download_report_pdf(
    project_id: str,
    report_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> Response:
    safe_proj = parse_project_uuid(project_id)
    safe_rep = parse_project_uuid(report_id)
    data, filename, mime = container.report_service.read_export_bytes(
        safe_proj, safe_rep, fmt="pdf"
    )
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Content-Disposition": build_rfc5987_content_disposition(filename),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )


@router.get("/{report_id}/export/xlsx")
def download_report_xlsx(
    project_id: str,
    report_id: str,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> Response:
    safe_proj = parse_project_uuid(project_id)
    safe_rep = parse_project_uuid(report_id)
    data, filename, mime = container.report_service.read_export_bytes(
        safe_proj, safe_rep, fmt="xlsx"
    )
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Content-Disposition": build_rfc5987_content_disposition(filename),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )
