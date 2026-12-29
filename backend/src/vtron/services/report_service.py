"""Phase 9: Report generation, storage, HTML preview, PDF & XLSX export service."""

from __future__ import annotations

import json
import uuid

from sqlalchemy.orm import Session, sessionmaker

from vtron.agents.reporting import generate_optional_narrative
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.clock import Clock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import ReportArtifact
from vtron.errors import ErrorCode, VtronError
from vtron.events.sse_hub import SseHub
from vtron.llm.provider import LlmProvider
from vtron.reports.html_template import render_report_html
from vtron.reports.pdf_exporter import render_html_to_pdf_bytes
from vtron.reports.report_builder import build_17_section_report_bundle
from vtron.reports.xlsx_exporter import export_report_xlsx_bytes, sanitize_export_filename
from vtron.schemas.enums import AuditDecision, SseEventType
from vtron.schemas.wave2 import (
    GenerateReportRequest,
    ReportArtifactDetailResponse,
    ReportArtifactSummaryResponse,
)
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.sanitizer import DataSanitizer


def _report_to_summary(row: ReportArtifact) -> ReportArtifactSummaryResponse:
    bundle = json.loads(row.report_bundle_json)
    qv = bundle.get("s16_quality_verdict", {})
    verdict = qv.get("readiness_verdict", "ready_with_risks")
    if verdict not in {"ready", "ready_with_risks", "blocked"}:
        verdict = "ready_with_risks"
    return ReportArtifactSummaryResponse(
        id=row.id,
        project_id=row.project_id,
        execution_run_id=row.execution_run_id,
        report_code=row.report_code,
        title=row.title,
        readiness_verdict=verdict,
        score_0_100=int(qv.get("score_0_100", 0)),
        metrics_source_verified=bool(bundle.get("metrics_source_verified", False)),
        has_pdf=bool(row.pdf_storage_path),
        has_xlsx=bool(row.xlsx_storage_path),
        pdf_sha256=row.pdf_sha256,
        xlsx_sha256=row.xlsx_sha256,
        generated_by=row.generated_by,
        created_at=row.created_at,
    )


class ReportService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        clock: Clock,
        audit: AuditLogger,
        artifact_store: LocalArtifactStore,
        engine_pool: PlaywrightEnginePool,
        sse_hub: SseHub,
        llm_provider: LlmProvider,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._clock = clock
        self._audit = audit
        self._artifact_store = artifact_store
        self._engine_pool = engine_pool
        self._sse_hub = sse_hub
        self._llm_provider = llm_provider

    async def generate_report(
        self, project_id: str, req: GenerateReportRequest
    ) -> ReportArtifactDetailResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as s:
            seq = repos.next_report_seq(s, project_id)
            report_code = f"RPT-{seq:04d}"
            bundle, qa_assessment, verified = build_17_section_report_bundle(
                s,
                project_id=project_id,
                execution_run_id=req.execution_run_id,
                report_code=report_code,
                title=req.title,
                clock=self._clock,
                audit=self._audit,
            )

        if not verified:
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                "Report SQL count reconciliation failed (metrics_source_verified=False).",
                retryable=False,
            )

        if req.run_ai_narrative:
            narrative = await generate_optional_narrative(
                bundle=bundle,
                llm_provider=self._llm_provider,
                prompts_dir=self._settings.prompts_dir,
                project_id=project_id,
                sanitizer=DataSanitizer(),
            )
            bundle["s02_executive_summary"]["summary"] = narrative
            bundle["s16_quality_verdict"]["rationale"] = narrative

        html_doc = render_report_html(bundle)
        pdf_path: str | None = None
        pdf_sha: str | None = None
        xlsx_path: str | None = None
        xlsx_sha: str | None = None
        report_id = str(uuid.uuid4())

        if req.include_pdf:
            pdf_bytes = await render_html_to_pdf_bytes(html_doc, engine_pool=self._engine_pool)
            stored_pdf = self._artifact_store.write_bytes(
                project_id,
                f"report-{report_code.lower()}.pdf",
                pdf_bytes,
                declared_mime="application/pdf",
            )
            pdf_path = stored_pdf.storage_path
            pdf_sha = stored_pdf.sha256_hash

        if req.include_xlsx:
            xlsx_bytes = export_report_xlsx_bytes(bundle)
            stored_xlsx = self._artifact_store.write_bytes(
                project_id,
                f"report-{report_code.lower()}.xlsx",
                xlsx_bytes,
                declared_mime=(
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ),
            )
            xlsx_path = stored_xlsx.storage_path
            xlsx_sha = stored_xlsx.sha256_hash

        title_str = str(bundle["s01_cover_metadata"]["title"])
        with self._session_factory() as s:
            row = ReportArtifact(
                id=report_id,
                project_id=project_id,
                execution_run_id=req.execution_run_id,
                report_code=report_code,
                title=title_str,
                report_bundle_json=json.dumps(bundle),
                pdf_storage_path=pdf_path,
                xlsx_storage_path=xlsx_path,
                pdf_sha256=pdf_sha,
                xlsx_sha256=xlsx_sha,
                generated_by="agent:reporting_agent",
                created_at=now_iso,
            )
            s.add(row)
            s.commit()
            summary = _report_to_summary(row)

        self._sse_hub.publish(
            event_type=SseEventType.REPORT_READY,
            project_id=project_id,
            execution_run_id=req.execution_run_id,
            payload={
                "report_id": report_id,
                "report_code": report_code,
                "verdict": qa_assessment.readiness_verdict,
                "score": qa_assessment.score_0_100,
            },
        )
        self._audit.append(
            project_id=project_id,
            actor="agent:reporting_agent",
            event_type="report.generated",
            target_ref=report_code,
            decision=AuditDecision.INFO,
            metadata={
                "verdict": qa_assessment.readiness_verdict,
                "score": qa_assessment.score_0_100,
                "metrics_source_verified": verified,
                "has_pdf": bool(pdf_path),
                "has_xlsx": bool(xlsx_path),
            },
        )
        return ReportArtifactDetailResponse(
            **summary.model_dump(),
            report_bundle=bundle,
            html_preview=html_doc,
        )

    def list_reports(self, project_id: str) -> list[ReportArtifactSummaryResponse]:
        with self._session_factory() as s:
            rows = repos.list_reports(s, project_id)
            return [_report_to_summary(r) for r in rows]

    def get_report_detail(
        self, project_id: str, report_id: str
    ) -> ReportArtifactDetailResponse:
        with self._session_factory() as s:
            row = repos.get_report(s, project_id, report_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Report not found for project.",
                    http_status=404,
                    retryable=False,
                )
            bundle = json.loads(row.report_bundle_json)
            summary = _report_to_summary(row)
        return ReportArtifactDetailResponse(
            **summary.model_dump(),
            report_bundle=bundle,
            html_preview=render_report_html(bundle),
        )

    def read_export_bytes(
        self, project_id: str, report_id: str, *, fmt: str
    ) -> tuple[bytes, str, str]:
        with self._session_factory() as s:
            row = repos.get_report(s, project_id, report_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Report not found for project.",
                    http_status=404,
                    retryable=False,
                )
            if fmt == "pdf":
                if not row.pdf_storage_path:
                    raise VtronError(
                        ErrorCode.ARTIFACT_PATH_INVALID,
                        "PDF export not available for this report.",
                        http_status=404,
                    )
                data = self._artifact_store.read_bytes(
                    project_id, row.pdf_storage_path, expected_sha256=row.pdf_sha256
                )
                return (
                    data,
                    sanitize_export_filename(f"{row.report_code}_{row.title}", ext=".pdf"),
                    "application/pdf",
                )
            if not row.xlsx_storage_path:
                raise VtronError(
                    ErrorCode.ARTIFACT_PATH_INVALID,
                    "Excel export not available for this report.",
                    http_status=404,
                )
            data = self._artifact_store.read_bytes(
                project_id, row.xlsx_storage_path, expected_sha256=row.xlsx_sha256
            )
            return (
                data,
                sanitize_export_filename(f"{row.report_code}_{row.title}", ext=".xlsx"),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
