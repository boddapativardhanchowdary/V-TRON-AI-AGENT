"""Phase 10: Multi-project compare, traceability graph, backup, retention prune & webhooks."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from vtron.clock import Clock, parse_utc_iso
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.engine import backup_sqlite_vacuum_into
from vtron.db.models import VcsWebhookConfig
from vtron.errors import ErrorCode, VtronError
from vtron.integrations.vcs_webhook import validate_outbound_webhook_url
from vtron.schemas.enums import (
    AuditDecision,
    BugStatus,
    TraceEntityType,
    TraceRelation,
    WebhookDirection,
    WebhookProvider,
)
from vtron.schemas.wave2 import (
    BackupResponse,
    CreateWebhookRequest,
    ProjectCompareItem,
    ProjectCompareResponse,
    RetentionPruneResponse,
    TraceabilityEdgeResponse,
    TraceabilityGraphResponse,
    WebhookConfigResponse,
)
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.ssrf_guard import SSRFGuard
from vtron.security.vault import CredentialVault
from vtron.services.regression_service import RegressionService


def _webhook_to_dto(row: VcsWebhookConfig) -> WebhookConfigResponse:
    return WebhookConfigResponse(
        id=row.id,
        project_id=row.project_id,
        provider=WebhookProvider(row.provider),
        direction=WebhookDirection(row.direction),
        event_filters=json.loads(row.event_filters_json),
        is_enabled=bool(row.is_enabled),
        key_version=row.key_version,
        created_at=row.created_at,
    )


class CollaborationService:
    def __init__(
        self,
        *,
        settings: Settings,
        engine: Engine,
        session_factory: sessionmaker[Session],
        clock: Clock,
        vault: CredentialVault,
        audit: AuditLogger,
        artifact_store: LocalArtifactStore,
        regression_service: RegressionService,
    ) -> None:
        self._settings = settings
        self._engine = engine
        self._session_factory = session_factory
        self._clock = clock
        self._vault = vault
        self._audit = audit
        self._artifact_store = artifact_store
        self._regression_service = regression_service

    def compare_projects(self, project_ids: list[str]) -> ProjectCompareResponse:
        items: list[ProjectCompareItem] = []
        with self._session_factory() as s:
            for pid in project_ids[:20]:
                proj = repos.get_project(s, pid)
                if proj is None:
                    continue
                env = repos.get_default_environment(s, pid)
                mods = repos.list_modules(s, pid)
                cases = repos.list_test_cases(s, pid)
                bugs = repos.list_bugs(s, pid)
                spend = repos.project_llm_spend_usd(s, pid)
                flaky = self._regression_service._collect_flaky_case_ids(s, pid)

                total_c = len(cases)
                pass_c = sum(1 for c in cases if c.execution_status == "PASS")
                fail_c = sum(1 for c in cases if c.execution_status == "FAIL")
                blk_c = sum(1 for c in cases if c.execution_status == "BLOCKED")
                exec_c = pass_c + fail_c + blk_c
                pass_rate = round((pass_c / exec_c) * 100.0, 1) if exec_c > 0 else 0.0
                covered_mods = len({c.module_id for c in cases})
                cov_pct = round((covered_mods / len(mods)) * 100.0, 1) if mods else 0.0

                items.append(
                    ProjectCompareItem(
                        project_id=proj.id,
                        project_name=proj.name,
                        env_type=env.env_type if env else None,
                        total_cases=total_c,
                        passed_cases=pass_c,
                        failed_cases=fail_c,
                        blocked_cases=blk_c,
                        pass_rate_pct=pass_rate,
                        total_bugs=len(bugs),
                        confirmed_bugs=sum(
                            1 for b in bugs if b.bug_status == BugStatus.CONFIRMED.value
                        ),
                        critical_bugs=sum(1 for b in bugs if b.severity == "Critical"),
                        module_coverage_pct=cov_pct,
                        flaky_cases_count=len(flaky),
                        llm_cost_usd=round(spend, 6),
                    )
                )
        return ProjectCompareResponse(projects=items)

    def get_traceability(self, project_id: str) -> TraceabilityGraphResponse:
        with self._session_factory() as s:
            if repos.get_project(s, project_id) is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            rows = repos.list_traceability_links(s, project_id, limit=500)
            links = [
                TraceabilityEdgeResponse(
                    id=r.id,
                    source_type=TraceEntityType(r.source_type),
                    source_id=r.source_id,
                    relation=TraceRelation(r.relation),
                    target_type=TraceEntityType(r.target_type),
                    target_id=r.target_id,
                    created_at=r.created_at,
                )
                for r in rows
            ]
        return TraceabilityGraphResponse(
            project_id=project_id, total_links=len(links), links=links
        )

    def create_backup(self) -> BackupResponse:
        now = self._clock.now()
        stamp = now.strftime("%Y%m%dT%H%M%SZ")
        filename = f"vtron-backup-{stamp}-{uuid.uuid4().hex[:6]}.db"
        dest = self._settings.backups_dir / filename
        backup_sqlite_vacuum_into(self._engine, dest)
        raw = dest.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        self._audit.append(
            project_id=None,
            actor="user",
            event_type="system.backup_created",
            target_ref=filename,
            decision=AuditDecision.INFO,
            metadata={"byte_size": len(raw), "sha256": sha},
        )
        return BackupResponse(
            filename=filename,
            byte_size=len(raw),
            sha256_hash=sha,
            created_at=self._clock.now_iso(),
        )

    def prune_retention(self, project_id: str) -> RetentionPruneResponse:
        now_dt = self._clock.now()
        pruned = 0
        reclaimed = 0
        preserved = 0
        with self._session_factory() as s:
            proj = repos.get_project(s, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            cutoff = now_dt - timedelta(days=proj.retention_days)
            # Protect ALL artifacts referenced by any confirmed bug!
            bugs = repos.list_bugs(s, project_id)
            protected_ids: set[str] = set()
            for b in bugs:
                if b.bug_status == BugStatus.CONFIRMED.value:
                    protected_ids.update(json.loads(b.screenshot_artifact_ids_json))
                    if b.execution_log_artifact_id:
                        protected_ids.add(b.execution_log_artifact_id)

            artifacts = repos.list_project_artifacts(s, project_id)
            for art in artifacts:
                is_report = art.storage_path.lower().endswith((".pdf", ".xlsx"))
                if art.pinned_retain or art.id in protected_ids or is_report:
                    preserved += 1
                    continue
                created_dt = parse_utc_iso(art.created_at)
                if created_dt < cutoff:
                    reclaimed += art.byte_size
                    pruned += 1
                    # Delete file safely inside ArtifactStore root
                    try:
                        import os

                        target = os.path.join(
                            self._artifact_store._project_dir(project_id, create=False),
                            art.storage_path,
                        )
                        if os.path.isfile(target) and not os.path.islink(target):
                            os.unlink(target)
                    except Exception:
                        pass
                    s.delete(art)
                else:
                    preserved += 1
            s.commit()
            retention_days = proj.retention_days

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="retention.pruned",
            target_ref=project_id,
            decision=AuditDecision.INFO,
            metadata={"pruned": pruned, "reclaimed_bytes": reclaimed, "preserved": preserved},
        )
        return RetentionPruneResponse(
            project_id=project_id,
            retention_days=retention_days,
            pruned_artifacts_count=pruned,
            reclaimed_bytes=reclaimed,
            preserved_pinned_or_bug_count=preserved,
        )

    def create_webhook(
        self, project_id: str, req: CreateWebhookRequest
    ) -> WebhookConfigResponse:
        guard = SSRFGuard(
            blocked_self_ports={self._settings.port},
            registered_origins=[],
            allow_unregistered_public=True,
        )
        safe_url = validate_outbound_webhook_url(req.target_url, ssrf_guard=guard)

        now_iso = self._clock.now_iso()
        wh_id = str(uuid.uuid4())
        with self._session_factory() as s:
            env = repos.get_default_environment(s, project_id)
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project/environment not found.",
                    http_status=404,
                    retryable=False,
                )
            blob = self._vault.encrypt_secret_blob(
                project_id=project_id,
                environment_id=env.id,
                entry_id=wh_id,
                handle_label=f"webhook:{req.provider.value}",
                payload={"target_url": safe_url, "hmac_secret": req.hmac_secret},
            )
            row = VcsWebhookConfig(
                id=wh_id,
                project_id=project_id,
                provider=req.provider.value,
                direction=req.direction.value,
                webhook_secret_blob_ciphertext=blob.ciphertext_hex,
                iv_hex=blob.iv_hex,
                auth_tag_hex=blob.auth_tag_hex,
                kdf_salt_hex=blob.kdf_salt_hex,
                aad_version=blob.aad_version,
                key_version=blob.key_version,
                event_filters_json=json.dumps(req.event_filters),
                is_enabled=1 if req.is_enabled else 0,
                created_at=now_iso,
            )
            s.add(row)
            s.commit()
            dto = _webhook_to_dto(row)

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="webhook.registered",
            target_ref=req.provider.value,
            decision=AuditDecision.INFO,
            metadata={"direction": req.direction.value, "is_enabled": req.is_enabled},
        )
        return dto

    def list_webhooks(self, project_id: str) -> list[WebhookConfigResponse]:
        with self._session_factory() as s:
            return [_webhook_to_dto(r) for r in repos.list_webhooks(s, project_id)]

    def delete_webhook(self, project_id: str, webhook_id: str) -> bool:
        with self._session_factory() as s:
            row = repos.get_webhook(s, project_id, webhook_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Webhook config not found for project.",
                    http_status=404,
                    retryable=False,
                )
            s.delete(row)
            s.commit()
        return True
