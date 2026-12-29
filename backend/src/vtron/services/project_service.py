"""Project registration, environment management, vaulting, and probe orchestration service."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from vtron.clock import Clock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import (
    AnalysisSnapshot,
    CredentialVaultEntry,
    Environment,
    EvidenceArtifact,
    Project,
)
from vtron.errors import ErrorCode, VtronError
from vtron.llm.provider import LlmProvider
from vtron.schemas.api import (
    AnalysisSnapshotResponse,
    CreateCredentialRequest,
    CreateEnvironmentRequest,
    CreateProjectRequest,
    CredentialMetadataResponse,
    DeleteProjectResponse,
    EnvironmentResponse,
    ProjectAnalysisOutput,
    ProjectDetailResponse,
    ProjectSummaryResponse,
    UpdateProjectRequest,
)
from vtron.schemas.enums import (
    ArtifactType,
    AuditDecision,
    BrowserEngine,
    ConnectionStatus,
    EnvironmentType,
    ProjectStatus,
)
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.prod_policy import assert_prod_not_expired, validate_environment_policy
from vtron.security.sanitizer import DataSanitizer, scrub_url_for_audit
from vtron.security.ssrf_guard import parse_and_validate_url
from vtron.security.vault import CredentialVault
from vtron.services.url_analyzer import analyze_target_url, build_ssrf_guard

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _make_slug(name: str, project_id: str) -> str:
    base = _SLUG_RE.sub("-", name.lower()).strip("-")[:40] or "project"
    return f"{base}-{project_id[:8]}"


def _env_to_dto(env: Environment) -> EnvironmentResponse:
    return EnvironmentResponse(
        id=env.id,
        project_id=env.project_id,
        name=env.name,
        env_type=EnvironmentType(env.env_type),
        base_url=env.base_url,
        allowed_origins=json.loads(env.allowed_origins_json),
        login_url=env.login_url,
        login_post_paths=json.loads(env.login_post_paths_json),
        allow_self_signed_tls=bool(env.allow_self_signed_tls),
        rate_limit_rps=env.rate_limit_rps,
        max_crawl_pages=env.max_crawl_pages,
        max_steps_per_test=env.max_steps_per_test,
        is_default=bool(env.is_default),
        connection_status=ConnectionStatus(env.connection_status),
        last_checked_at=env.last_checked_at,
        last_error_summary=env.last_error_summary,
        prod_read_only=bool(env.prod_read_only),
        prod_authorized_by=env.prod_authorized_by,
        prod_authorized_at=env.prod_authorized_at,
        prod_expires_at=env.prod_expires_at,
        prod_revoked_at=env.prod_revoked_at,
        created_at=env.created_at,
        updated_at=env.updated_at,
    )


def _cred_to_dto(entry: CredentialVaultEntry) -> CredentialMetadataResponse:
    return CredentialMetadataResponse(
        id=entry.id,
        project_id=entry.project_id,
        environment_id=entry.environment_id,
        handle_label=entry.handle_label,
        account_role=entry.account_role,
        is_dedicated_test_account=bool(entry.is_dedicated_test_account),
        key_version=entry.key_version,
        last_used_at=entry.last_used_at,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


def _analysis_to_dto(snap: AnalysisSnapshot) -> AnalysisSnapshotResponse:
    parsed = (
        ProjectAnalysisOutput.model_validate_json(snap.analysis_json)
        if snap.analysis_json
        else None
    )
    return AnalysisSnapshotResponse(
        id=snap.id,
        project_id=snap.project_id,
        environment_id=snap.environment_id,
        connection_status=ConnectionStatus(snap.connection_status),
        final_url=snap.final_url,
        http_status=snap.http_status,
        page_title=snap.page_title,
        auth_wall_detected=bool(snap.auth_wall_detected),
        injection_suspect=bool(snap.injection_suspect),
        browser_probe_executed=bool(snap.browser_probe_executed),
        browser_probe_note=snap.browser_probe_note,
        screenshot_artifact_id=snap.screenshot_artifact_id,
        analysis=parsed,
        error_code=snap.error_code,
        error_message=snap.error_message,
        llm_mode_used=snap.llm_mode_used,
        prompt_version=snap.prompt_version,
        created_at=snap.created_at,
    )


class ProjectService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        clock: Clock,
        vault: CredentialVault,
        audit: AuditLogger,
        artifact_store: LocalArtifactStore,
        llm_provider: LlmProvider,
        session_store: Any | None = None,
        engine_pool: Any | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._clock = clock
        self._vault = vault
        self._audit = audit
        self._artifact_store = artifact_store
        self._llm_provider = llm_provider
        self._session_store = session_store
        self._engine_pool = engine_pool

    def _validate_and_normalize_origins(
        self,
        base_url: str,
        allowed_origins: list[str],
        *,
        login_url: str | None = None,
        project_id: str | None = None,
    ) -> tuple[str, list[str], str | None]:
        offending_url = base_url
        try:
            base_target = parse_and_validate_url(base_url)
            normalized_origins: list[str] = [base_target.origin.to_str()]
            for raw in allowed_origins:
                if raw.strip():
                    offending_url = raw.strip()
                    origin_str = parse_and_validate_url(offending_url).origin.to_str()
                    if origin_str not in normalized_origins:
                        normalized_origins.append(origin_str)
            offending_url = base_target.url
            guard = build_ssrf_guard(
                vtron_port=self._settings.port,
                base_url=base_target.url,
                allowed_origins=normalized_origins,
            )
            login_url_canon: str | None = None
            if login_url and login_url.strip():
                offending_url = login_url.strip()
                login_target = guard.validate_url(
                    offending_url, require_registered_origin=True
                )
                login_url_canon = login_target.url
            return base_target.url, normalized_origins, login_url_canon
        except VtronError as exc:
            self._audit.append(
                project_id=project_id,
                actor="user",
                event_type="url.ssrf_blocked",
                target_ref=scrub_url_for_audit(offending_url),
                decision=AuditDecision.DENY,
                metadata={"error_code": exc.error_code.value},
            )
            raise

    def list_project_summaries(self) -> list[ProjectSummaryResponse]:
        with self._session_factory() as session:
            projects = repos.list_projects(session)
            summaries: list[ProjectSummaryResponse] = []
            for proj in projects:
                env = repos.get_default_environment(session, proj.id)
                creds = repos.list_credentials(session, proj.id)
                analysis = repos.get_latest_analysis(session, proj.id)
                summaries.append(
                    ProjectSummaryResponse(
                        id=proj.id,
                        slug=proj.slug,
                        name=proj.name,
                        description=proj.description,
                        status=ProjectStatus(proj.status),
                        default_browser=BrowserEngine(proj.default_browser),
                        max_run_cost_usd=proj.max_run_cost_usd,
                        primary_env_type=EnvironmentType(env.env_type) if env else None,
                        primary_base_url=env.base_url if env else None,
                        connection_status=(
                            ConnectionStatus(env.connection_status)
                            if env
                            else ConnectionStatus.UNKNOWN
                        ),
                        last_checked_at=env.last_checked_at if env else None,
                        credentials_count=len(creds),
                        injection_suspect=bool(analysis.injection_suspect) if analysis else False,
                        created_at=proj.created_at,
                        updated_at=proj.updated_at,
                    )
                )
            return summaries

    def get_project_detail(self, project_id: str) -> ProjectDetailResponse:
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    "Check the project ID and retry.",
                    http_status=404,
                    retryable=False,
                )
            envs = repos.list_environments(session, project_id)
            creds = repos.list_credentials(session, project_id)
            latest = repos.get_latest_analysis(session, project_id)
            return ProjectDetailResponse(
                id=proj.id,
                slug=proj.slug,
                name=proj.name,
                description=proj.description,
                additional_requirements=proj.additional_requirements,
                status=ProjectStatus(proj.status),
                default_browser=BrowserEngine(proj.default_browser),
                retention_days=proj.retention_days,
                max_run_cost_usd=proj.max_run_cost_usd,
                environments=[_env_to_dto(e) for e in envs],
                credentials=[_cred_to_dto(c) for c in creds],
                latest_analysis=_analysis_to_dto(latest) if latest else None,
                created_at=proj.created_at,
                updated_at=proj.updated_at,
            )

    async def register_project(self, req: CreateProjectRequest) -> ProjectDetailResponse:
        canon_url, norm_origins, login_url_canon = self._validate_and_normalize_origins(
            req.base_url,
            req.allowed_origins,
            login_url=req.login_url,
        )

        (
            rps,
            max_pages,
            max_steps,
            prod_by,
            prod_stmt,
            prod_auth_at,
            prod_exp_at,
        ) = validate_environment_policy(
            env_type=req.env_type,
            allow_self_signed_tls=req.allow_self_signed_tls,
            prod_authorization=req.prod_authorization,
            clock=self._clock,
            base_url=canon_url,
        )

        now_iso = self._clock.now_iso()
        project_id = str(uuid.uuid4())
        env_id = str(uuid.uuid4())
        clamped_cost = min(req.max_run_cost_usd, self._settings.max_run_cost_usd)

        with self._session_factory() as session:
            proj = Project(
                id=project_id,
                slug=_make_slug(req.name, project_id),
                name=req.name.strip(),
                description=req.description.strip() if req.description else None,
                status=ProjectStatus.ACTIVE.value,
                additional_requirements=(
                    req.additional_requirements.strip() if req.additional_requirements else None
                ),
                default_browser=req.default_browser.value,
                retention_days=req.retention_days,
                max_run_cost_usd=clamped_cost,
                created_at=now_iso,
                updated_at=now_iso,
            )
            repos.create_project(session, proj)

            env = Environment(
                id=env_id,
                project_id=project_id,
                name=req.environment_name.strip(),
                env_type=req.env_type.value,
                base_url=canon_url,
                allowed_origins_json=json.dumps(norm_origins),
                login_url=login_url_canon,
                login_post_paths_json=json.dumps(req.login_post_paths),
                allow_self_signed_tls=1 if req.allow_self_signed_tls else 0,
                rate_limit_rps=rps,
                max_crawl_pages=max_pages,
                max_steps_per_test=max_steps,
                is_default=1,
                connection_status=ConnectionStatus.UNKNOWN.value,
                prod_authorized_by=prod_by,
                prod_authorization_statement=prod_stmt,
                prod_authorized_at=prod_auth_at,
                prod_expires_at=prod_exp_at,
                prod_read_only=1,
                prod_revoked_at=None,
                created_at=now_iso,
                updated_at=now_iso,
            )
            session.add(env)
            session.flush()

            if req.initial_credential is not None:
                entry_id = str(uuid.uuid4())
                blob = self._vault.encrypt_secret_blob(
                    project_id=project_id,
                    environment_id=env_id,
                    entry_id=entry_id,
                    handle_label=req.initial_credential.handle_label,
                    payload={
                        "username": req.initial_credential.username,
                        "password": req.initial_credential.password,
                        "extra_fields": {},
                    },
                )
                session.add(
                    CredentialVaultEntry(
                        id=entry_id,
                        project_id=project_id,
                        environment_id=env_id,
                        handle_label=req.initial_credential.handle_label,
                        account_role=req.initial_credential.account_role,
                        secret_blob_ciphertext=blob.ciphertext_hex,
                        iv_hex=blob.iv_hex,
                        auth_tag_hex=blob.auth_tag_hex,
                        kdf_salt_hex=blob.kdf_salt_hex,
                        aad_version=blob.aad_version,
                        key_version=blob.key_version,
                        is_dedicated_test_account=(
                            1 if req.initial_credential.is_dedicated_test_account else 0
                        ),
                        created_at=now_iso,
                        updated_at=now_iso,
                    )
                )
            session.commit()

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="project.registered",
            target_ref=canon_url,
            decision=AuditDecision.INFO,
            metadata={
                "env_type": req.env_type.value,
                "has_initial_credential": req.initial_credential is not None,
                "prod_authorized": req.env_type == EnvironmentType.PROD,
            },
        )

        if req.auto_probe:
            try:
                await self.probe_project(
                    project_id,
                    environment_id=env_id,
                    run_browser_probe=True,
                    run_ai_analysis=True,
                )
            except VtronError as exc:
                self._audit.append(
                    project_id=project_id,
                    actor="system",
                    event_type="project.auto_probe_failed",
                    target_ref=canon_url,
                    decision=AuditDecision.DENY,
                    metadata={"error_code": exc.error_code.value},
                )
                # Fail closed on replay/pricing/budget/prod-expiry errors (no silent green 201)
                raise

        return self.get_project_detail(project_id)

    def update_project(self, project_id: str, req: UpdateProjectRequest) -> ProjectDetailResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            if req.name is not None:
                proj.name = req.name.strip()
            if req.description is not None:
                proj.description = req.description.strip()
            if req.additional_requirements is not None:
                proj.additional_requirements = req.additional_requirements.strip()
            if req.default_browser is not None:
                proj.default_browser = req.default_browser.value
            if req.retention_days is not None:
                proj.retention_days = req.retention_days
            if req.max_run_cost_usd is not None:
                proj.max_run_cost_usd = min(req.max_run_cost_usd, self._settings.max_run_cost_usd)
            if req.status is not None:
                proj.status = req.status.value
            proj.updated_at = now_iso
            session.commit()

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="project.updated",
            target_ref=project_id,
            decision=AuditDecision.INFO,
        )
        return self.get_project_detail(project_id)

    def create_environment(
        self, project_id: str, req: CreateEnvironmentRequest
    ) -> EnvironmentResponse:
        canon_url, norm_origins, login_url_canon = self._validate_and_normalize_origins(
            req.base_url,
            req.allowed_origins,
            login_url=req.login_url,
            project_id=project_id,
        )
        (
            rps,
            max_pages,
            max_steps,
            prod_by,
            prod_stmt,
            prod_auth_at,
            prod_exp_at,
        ) = validate_environment_policy(
            env_type=req.env_type,
            allow_self_signed_tls=req.allow_self_signed_tls,
            prod_authorization=req.prod_authorization,
            clock=self._clock,
            base_url=canon_url,
            requested_rps=req.rate_limit_rps,
            requested_max_pages=req.max_crawl_pages,
            requested_max_steps=req.max_steps_per_test,
        )
        now_iso = self._clock.now_iso()
        env_id = str(uuid.uuid4())
        with self._session_factory() as session:
            if repos.get_project(session, project_id) is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            env = Environment(
                id=env_id,
                project_id=project_id,
                name=req.name.strip(),
                env_type=req.env_type.value,
                base_url=canon_url,
                allowed_origins_json=json.dumps(norm_origins),
                login_url=login_url_canon,
                login_post_paths_json=json.dumps(req.login_post_paths),
                allow_self_signed_tls=1 if req.allow_self_signed_tls else 0,
                rate_limit_rps=rps,
                max_crawl_pages=max_pages,
                max_steps_per_test=max_steps,
                is_default=1 if req.is_default else 0,
                connection_status=ConnectionStatus.UNKNOWN.value,
                prod_authorized_by=prod_by,
                prod_authorization_statement=prod_stmt,
                prod_authorized_at=prod_auth_at,
                prod_expires_at=prod_exp_at,
                prod_read_only=1,
                created_at=now_iso,
                updated_at=now_iso,
            )
            session.add(env)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment name already exists or violates policy constraint.",
                    retryable=False,
                ) from exc

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="environment.created",
            target_ref=canon_url,
            decision=AuditDecision.INFO,
            metadata={"env_type": req.env_type.value},
        )
        return _env_to_dto(env)

    def create_credential(
        self, project_id: str, req: CreateCredentialRequest
    ) -> CredentialMetadataResponse:
        now_iso = self._clock.now_iso()
        entry_id = str(uuid.uuid4())
        with self._session_factory() as session:
            env = repos.get_environment(session, project_id, req.environment_id)
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment not found for this project.",
                    http_status=404,
                    retryable=False,
                )
            blob = self._vault.encrypt_secret_blob(
                project_id=project_id,
                environment_id=req.environment_id,
                entry_id=entry_id,
                handle_label=req.handle_label,
                payload={
                    "username": req.username,
                    "password": req.password,
                    "extra_fields": req.extra_fields,
                },
            )
            entry = CredentialVaultEntry(
                id=entry_id,
                project_id=project_id,
                environment_id=req.environment_id,
                handle_label=req.handle_label,
                account_role=req.account_role,
                secret_blob_ciphertext=blob.ciphertext_hex,
                iv_hex=blob.iv_hex,
                auth_tag_hex=blob.auth_tag_hex,
                kdf_salt_hex=blob.kdf_salt_hex,
                aad_version=blob.aad_version,
                key_version=blob.key_version,
                is_dedicated_test_account=1 if req.is_dedicated_test_account else 0,
                created_at=now_iso,
                updated_at=now_iso,
            )
            session.add(entry)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    f"Credential handle {req.handle_label!r} already exists in this project.",
                    retryable=False,
                ) from exc

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="credential.stored",
            target_ref=f"cred:{req.handle_label}",
            decision=AuditDecision.INFO,
            metadata={"environment_id": req.environment_id, "key_version": blob.key_version},
        )
        return _cred_to_dto(entry)

    async def probe_project(
        self,
        project_id: str,
        *,
        environment_id: str | None = None,
        run_browser_probe: bool = True,
        run_ai_analysis: bool = True,
    ) -> AnalysisSnapshotResponse:
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            env = (
                repos.get_environment(session, project_id, environment_id)
                if environment_id
                else repos.get_default_environment(session, project_id)
            )
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment not found for project.",
                    http_status=404,
                    retryable=False,
                )
            assert_prod_not_expired(
                env_type=EnvironmentType(env.env_type),
                prod_expires_at=env.prod_expires_at,
                prod_revoked_at=env.prod_revoked_at,
                clock=self._clock,
            )
            creds = repos.list_credentials(session, project_id)
            cred_handles = [f"cred:{c.handle_label}" for c in creds]
            env_snapshot = (
                env.id,
                env.base_url,
                json.loads(env.allowed_origins_json),
                EnvironmentType(env.env_type),
                bool(env.allow_self_signed_tls),
                proj.description,
                proj.additional_requirements,
                env.prod_expires_at,
                env.prod_revoked_at,
                tuple(json.loads(env.login_post_paths_json)),
            )

        run_sanitizer = DataSanitizer(
            [
                self._settings.master_key.get_secret_value(),
                self._settings.admin_token.get_secret_value(),
                *(
                    [self._settings.gemini_api_key.get_secret_value()]
                    if self._settings.gemini_api_key is not None
                    else []
                ),
            ]
        )

        result = await analyze_target_url(
            settings=self._settings,
            llm_provider=self._llm_provider,
            project_id=project_id,
            environment_id=env_snapshot[0],
            base_url=env_snapshot[1],
            allowed_origins=env_snapshot[2],
            env_type=env_snapshot[3],
            allow_self_signed_tls=env_snapshot[4],
            description=env_snapshot[5],
            additional_requirements=env_snapshot[6],
            has_credentials=len(cred_handles) > 0,
            credential_handles=cred_handles,
            run_browser_probe=run_browser_probe,
            run_ai_analysis=run_ai_analysis,
            sanitizer=run_sanitizer,
            engine_pool=self._engine_pool,
            prod_expires_at=env_snapshot[7],
            prod_revoked_at=env_snapshot[8],
            login_post_paths=env_snapshot[9],
            clock=self._clock,
        )

        now_iso = self._clock.now_iso()
        snap_id = str(uuid.uuid4())
        screenshot_artifact_id: str | None = None

        with self._session_factory() as session:
            if result.screenshot_bytes:
                stored = self._artifact_store.write_bytes(
                    project_id,
                    f"probe-{snap_id[:8]}.png",
                    result.screenshot_bytes,
                    declared_mime="image/png",
                )
                art_id = str(uuid.uuid4())
                session.add(
                    EvidenceArtifact(
                        id=art_id,
                        project_id=project_id,
                        artifact_type=ArtifactType.SCREENSHOT.value,
                        storage_path=stored.storage_path,
                        mime_type=stored.mime_type,
                        byte_size=stored.byte_size,
                        sha256_hash=stored.sha256_hash,
                        redacted=1,
                        pinned_retain=0,
                        created_at=now_iso,
                    )
                )
                session.flush()
                screenshot_artifact_id = art_id

            env_row = repos.get_environment(session, project_id, env_snapshot[0])
            if env_row is not None:
                env_row.connection_status = result.connection_status.value
                env_row.last_checked_at = now_iso
                env_row.last_error_summary = result.error_message
                env_row.updated_at = now_iso

            snap = AnalysisSnapshot(
                id=snap_id,
                project_id=project_id,
                environment_id=env_snapshot[0],
                connection_status=result.connection_status.value,
                final_url=result.final_url,
                http_status=result.http_status,
                page_title=result.page_title,
                auth_wall_detected=1 if result.auth_wall_detected else 0,
                injection_suspect=1 if result.injection_suspect else 0,
                browser_probe_executed=1 if result.browser_probe_executed else 0,
                browser_probe_note=result.browser_probe_note,
                screenshot_artifact_id=screenshot_artifact_id,
                analysis_json=result.analysis.model_dump_json(),
                error_code=result.error_code.value if result.error_code else None,
                error_message=result.error_message,
                llm_mode_used=result.llm_mode_used,
                prompt_version=result.prompt_version,
                created_at=now_iso,
            )
            session.add(snap)

            repos.record_trace_span(
                session,
                project_id=project_id,
                name="agent.project_analysis",
                status="error" if result.error_code else "ok",
                started_at=now_iso,
                agent_id="project_analysis_agent",
                model_name=result.llm_mode_used,
                prompt_version=result.prompt_version,
                input_tokens=result.llm_tokens_in,
                output_tokens=result.llm_tokens_out,
                # LLM cost is already reconciled & persisted by TokenBudgetMeter in 'llm.call';
                # record 0.0 here so daily_llm_spend_usd never double-counts Phase 1 spend!
                cost_usd=0.0,
                error_code=result.error_code.value if result.error_code else None,
                attributes={
                    "connection_status": result.connection_status.value,
                    "reported_cost_usd": result.llm_cost_usd,
                },
            )
            session.commit()

        decision = (
            AuditDecision.WARN
            if result.injection_suspect
            else (
                AuditDecision.BLOCKED
                if result.error_code == ErrorCode.SSRF_BLOCKED
                else AuditDecision.INFO
            )
        )
        self._audit.append(
            project_id=project_id,
            actor="agent:project_analysis_agent",
            event_type=(
                "PROMPT_INJECTION_DETECTED" if result.injection_suspect else "project.probed"
            ),
            target_ref=result.final_url or env_snapshot[1],
            decision=decision,
            metadata={
                "connection_status": result.connection_status.value,
                "http_status": result.http_status,
                "auth_wall_detected": result.auth_wall_detected,
                "browser_probe_executed": result.browser_probe_executed,
                "error_code": result.error_code.value if result.error_code else None,
            },
        )
        return _analysis_to_dto(snap)

    def delete_project(self, project_id: str) -> DeleteProjectResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            cancelled_jobs = repos.cancel_active_jobs_for_project(session, project_id, now_iso)
            repos.cancel_active_crawls_for_project(session, project_id, now_iso)
            # Delete Phases 2-10 rows bottom-up inside transaction to satisfy composite FKs
            from sqlalchemy import delete as _delete
            from sqlalchemy import update as _update

            from vtron.db.models import (
                ApiEndpoint,
                ApprovalRequest,
                BugReport,
                BugStatusHistory,
                CrawlSession,
                DbConnection,
                DiffFinding,
                ExecutionRun,
                InteractiveElement,
                Job,
                KnowledgeMap,
                Module,
                PageNode,
                RegressionSuite,
                RegressionSuiteCase,
                ReportArtifact,
                TestApproval,
                TestCase,
                TestExecutionStep,
                TestPlan,
                TraceabilityLink,
                VcsWebhookConfig,
                Workflow,
                WorkflowEdge,
            )

            session.execute(
                _delete(VcsWebhookConfig).where(VcsWebhookConfig.project_id == project_id)
            )
            session.execute(
                _delete(ReportArtifact).where(ReportArtifact.project_id == project_id)
            )
            session.execute(
                _delete(TraceabilityLink).where(TraceabilityLink.project_id == project_id)
            )
            session.execute(
                _delete(BugStatusHistory).where(BugStatusHistory.project_id == project_id)
            )
            session.execute(_delete(BugReport).where(BugReport.project_id == project_id))
            session.execute(
                _delete(ApprovalRequest).where(ApprovalRequest.project_id == project_id)
            )
            session.execute(
                _delete(TestExecutionStep).where(TestExecutionStep.project_id == project_id)
            )
            session.execute(
                _delete(RegressionSuiteCase).where(RegressionSuiteCase.project_id == project_id)
            )
            session.execute(
                _update(RegressionSuite)
                .where(RegressionSuite.project_id == project_id)
                .values(last_run_id=None)
            )
            session.execute(
                _delete(ExecutionRun).where(ExecutionRun.project_id == project_id)
            )
            session.execute(
                _delete(RegressionSuite).where(RegressionSuite.project_id == project_id)
            )
            session.execute(_delete(TestApproval).where(TestApproval.project_id == project_id))
            session.execute(_delete(TestCase).where(TestCase.project_id == project_id))
            session.execute(_delete(TestPlan).where(TestPlan.project_id == project_id))
            session.execute(_delete(DiffFinding).where(DiffFinding.project_id == project_id))
            session.execute(_delete(Workflow).where(Workflow.project_id == project_id))
            session.execute(_delete(Module).where(Module.project_id == project_id))
            session.execute(_delete(DbConnection).where(DbConnection.project_id == project_id))
            session.execute(_delete(WorkflowEdge).where(WorkflowEdge.project_id == project_id))
            session.execute(_delete(ApiEndpoint).where(ApiEndpoint.project_id == project_id))
            session.execute(
                _delete(InteractiveElement).where(InteractiveElement.project_id == project_id)
            )
            session.execute(_delete(PageNode).where(PageNode.project_id == project_id))
            session.execute(_delete(CrawlSession).where(CrawlSession.project_id == project_id))
            session.execute(
                _update(KnowledgeMap)
                .where(KnowledgeMap.project_id == project_id)
                .values(parent_map_id=None)
            )
            session.execute(_delete(KnowledgeMap).where(KnowledgeMap.project_id == project_id))
            session.execute(_delete(Job).where(Job.project_id == project_id))
            session.delete(proj)
            session.commit()

        # Delete artifacts and encrypted sessions safely AFTER cancelling jobs and DB cascade
        self._artifact_store.delete_project_dir(project_id)
        if self._session_store is not None:
            self._session_store.delete_project_sessions(project_id)

        # Log deletion — audit_events has NO FK cascade, so all prior entries remain intact!
        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="project.deleted",
            target_ref=project_id,
            decision=AuditDecision.INFO,
            metadata={"cancelled_jobs": cancelled_jobs},
        )
        with self._session_factory() as session:
            preserved = repos.count_audit_events_for_project(session, project_id)

        return DeleteProjectResponse(
            deleted_project_id=project_id,
            cancelled_jobs=cancelled_jobs,
            audit_events_preserved=preserved,
        )
