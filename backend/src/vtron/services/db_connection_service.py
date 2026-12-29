"""Opt-in read-only target DB connection registry, verifier, introspector, & query runner."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from vtron.clock import Clock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import DbConnection
from vtron.db.sql_ast_guard import validate_and_bound_readonly_sql
from vtron.db.sqlite_ro_worker import (
    DEFAULT_TIMEOUT_S,
    run_sqlite_worker_subprocess,
    validate_sqlite_db_path,
)
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import AuditDecision, DbEngine
from vtron.schemas.wave1 import (
    CreateDbConnectionRequest,
    DbConnectionResponse,
    DbQueryRequest,
    DbQueryResponse,
    DbSchemaResponse,
    DbSchemaTableInfo,
    VerifyDbConnectionResponse,
)
from vtron.security.vault import CredentialVault, EncryptedVaultBlob


def _conn_to_dto(row: DbConnection) -> DbConnectionResponse:
    return DbConnectionResponse(
        id=row.id,
        project_id=row.project_id,
        environment_id=row.environment_id,
        engine=DbEngine(row.engine),
        label=row.label,
        read_only_verified=bool(row.read_only_verified),
        allowed_schemas=json.loads(row.allowed_schemas_json),
        pii_mask_columns=json.loads(row.pii_mask_columns_json),
        is_enabled=bool(row.is_enabled),
        created_at=row.created_at,
    )


class DbConnectionService:
    """Manages encrypted single-blob DB connections & enforces sqlglot + worker isolation."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        clock: Clock,
        vault: CredentialVault,
        audit: AuditLogger,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._clock = clock
        self._vault = vault
        self._audit = audit

    def _blocked_dirs(self) -> list[str]:
        return [str(self._settings.workspace_root), str(self._settings.data_dir)]

    def create_connection(
        self, project_id: str, req: CreateDbConnectionRequest
    ) -> DbConnectionResponse:
        # Validate SQLite paths immediately at registration time (fail closed!)
        if req.engine == DbEngine.SQLITE:
            raw_path = str(req.connection_config.get("path") or "")
            validate_sqlite_db_path(raw_path, blocked_dirs=self._blocked_dirs())
        elif not req.connection_config.get("host"):
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                f"{req.engine.value} connection_config requires 'host'.",
                retryable=False,
            )

        now_iso = self._clock.now_iso()
        conn_id = str(uuid.uuid4())
        with self._session_factory() as session:
            env = repos.get_environment(session, project_id, req.environment_id)
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment not found for project.",
                    http_status=404,
                    retryable=False,
                )
            blob = self._vault.encrypt_secret_blob(
                project_id=project_id,
                environment_id=req.environment_id,
                entry_id=conn_id,
                handle_label=f"db:{req.label}",
                payload=dict(req.connection_config),
            )
            row = DbConnection(
                id=conn_id,
                project_id=project_id,
                environment_id=req.environment_id,
                engine=req.engine.value,
                label=req.label,
                connection_blob_ciphertext=blob.ciphertext_hex,
                iv_hex=blob.iv_hex,
                auth_tag_hex=blob.auth_tag_hex,
                kdf_salt_hex=blob.kdf_salt_hex,
                aad_version=blob.aad_version,
                key_version=blob.key_version,
                read_only_verified=0,
                allowed_schemas_json=json.dumps(req.allowed_schemas),
                pii_mask_columns_json=json.dumps(req.pii_mask_columns),
                is_enabled=1 if req.is_enabled else 0,
                created_at=now_iso,
            )
            session.add(row)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    f"DB connection label {req.label!r} already exists in project.",
                    retryable=False,
                ) from exc
            dto = _conn_to_dto(row)

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="db_connection.registered",
            target_ref=f"db:{req.label}",
            decision=AuditDecision.INFO,
            metadata={"engine": req.engine.value},
        )
        return dto

    def list_connections(self, project_id: str) -> list[DbConnectionResponse]:
        with self._session_factory() as session:
            rows = repos.list_db_connections(session, project_id)
            return [_conn_to_dto(r) for r in rows]

    def delete_connection(self, project_id: str, conn_id: str) -> bool:
        with self._session_factory() as session:
            row = repos.get_db_connection(session, project_id, conn_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "DB connection not found for project.",
                    http_status=404,
                    retryable=False,
                )
            label = row.label
            session.delete(row)
            session.commit()
        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="db_connection.deleted",
            target_ref=f"db:{label}",
            decision=AuditDecision.INFO,
        )
        return True

    def _decrypt_config(self, row: DbConnection) -> dict[str, Any]:
        blob = EncryptedVaultBlob(
            ciphertext_hex=row.connection_blob_ciphertext,
            iv_hex=row.iv_hex,
            auth_tag_hex=row.auth_tag_hex,
            kdf_salt_hex=row.kdf_salt_hex,
            aad_version=row.aad_version,
            key_version=row.key_version,
        )
        return self._vault.decrypt_secret_blob(
            project_id=row.project_id,
            environment_id=row.environment_id,
            entry_id=row.id,
            handle_label=f"db:{row.label}",
            blob=blob,
        )

    async def verify_connection(
        self, project_id: str, conn_id: str
    ) -> VerifyDbConnectionResponse:
        with self._session_factory() as session:
            row = repos.get_db_connection(session, project_id, conn_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "DB connection not found for project.",
                    http_status=404,
                    retryable=False,
                )
            engine = DbEngine(row.engine)
            cfg = self._decrypt_config(row)
            label = row.label

        if engine != DbEngine.SQLITE:
            driver = "psycopg" if engine == DbEngine.POSTGRES else "pymysql"
            msg = (
                f"{engine.value} read-only verification requires optional driver '{driver}' "
                "which is not installed in this local environment."
            )
            return VerifyDbConnectionResponse(
                connection_id=conn_id,
                engine=engine,
                read_only_verified=False,
                message=msg,
                tables_sample=[],
            )

        db_path = str(cfg.get("path") or "")
        cfg.clear()
        result = await asyncio.to_thread(
            run_sqlite_worker_subprocess,
            db_path=db_path,
            mode="introspect",
            blocked_dirs=self._blocked_dirs(),
            timeout_s=DEFAULT_TIMEOUT_S,
        )

        with self._session_factory() as session:
            row = repos.get_db_connection(session, project_id, conn_id)
            if row is not None:
                row.read_only_verified = 1
                session.commit()

        sample = [str(t.get("name")) for t in result.tables[:15]]
        self._audit.append(
            project_id=project_id,
            actor="system",
            event_type="db_connection.verified",
            target_ref=f"db:{label}",
            decision=AuditDecision.ALLOW,
            metadata={"engine": engine.value, "tables_found": len(result.tables)},
        )
        return VerifyDbConnectionResponse(
            connection_id=conn_id,
            engine=engine,
            read_only_verified=True,
            message=f"Verified read-only SQLite access ({len(result.tables)} tables).",
            tables_sample=sample,
        )

    async def introspect_schema(self, project_id: str, conn_id: str) -> DbSchemaResponse:
        with self._session_factory() as session:
            row = repos.get_db_connection(session, project_id, conn_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "DB connection not found.",
                    http_status=404,
                    retryable=False,
                )
            engine = DbEngine(row.engine)
            cfg = self._decrypt_config(row)
        if engine != DbEngine.SQLITE:
            raise VtronError(
                ErrorCode.DB_QUERY_FORBIDDEN,
                f"Optional driver for {engine.value} is not installed locally.",
                retryable=False,
            )
        db_path = str(cfg.get("path") or "")
        cfg.clear()
        res = await asyncio.to_thread(
            run_sqlite_worker_subprocess,
            db_path=db_path,
            mode="introspect",
            blocked_dirs=self._blocked_dirs(),
            timeout_s=DEFAULT_TIMEOUT_S,
        )
        return DbSchemaResponse(
            connection_id=conn_id,
            engine=engine,
            tables=[
                DbSchemaTableInfo(name=str(t["name"]), columns=[str(c) for c in t["columns"]])
                for t in res.tables
            ],
            truncated=res.truncated,
        )

    async def execute_readonly_query(
        self,
        project_id: str,
        conn_id: str,
        req: DbQueryRequest,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> DbQueryResponse:
        with self._session_factory() as session:
            row = repos.get_db_connection(session, project_id, conn_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "DB connection not found for project.",
                    http_status=404,
                    retryable=False,
                )
            if not row.is_enabled:
                raise VtronError(
                    ErrorCode.DB_QUERY_FORBIDDEN,
                    "DB connection is disabled.",
                    retryable=False,
                )
            engine = DbEngine(row.engine)
            allowed_schemas = tuple(json.loads(row.allowed_schemas_json))
            pii_cols = list(json.loads(row.pii_mask_columns_json))
            cfg = self._decrypt_config(row)
            label = row.label

        # Always run strict sqlglot AST guard BEFORE dispatching to any engine!
        validated = validate_and_bound_readonly_sql(
            req.sql,
            dialect=engine.value,
            max_limit=req.limit,
            allowed_schemas=allowed_schemas or None,
        )

        if engine != DbEngine.SQLITE:
            raise VtronError(
                ErrorCode.DB_QUERY_FORBIDDEN,
                f"Optional driver for {engine.value} is not installed locally; "
                "configure sqlite or install the driver package.",
                retryable=False,
            )

        db_path = str(cfg.get("path") or "")
        cfg.clear()
        res = await asyncio.to_thread(
            run_sqlite_worker_subprocess,
            db_path=db_path,
            mode="query",
            sql=validated.sql,
            limit=validated.limit_applied,
            pii_mask_columns=pii_cols,
            blocked_dirs=self._blocked_dirs(),
            timeout_s=min(timeout_s, DEFAULT_TIMEOUT_S),
        )
        self._audit.append(
            project_id=project_id,
            actor="agent:test_execution_agent",
            event_type="db.query_readonly",
            target_ref=f"db:{label}",
            decision=AuditDecision.ALLOW,
            metadata={
                "engine": engine.value,
                "row_count": res.row_count,
                "truncated": res.truncated,
                "execution_ms": res.execution_ms,
            },
        )
        return DbQueryResponse(
            connection_id=conn_id,
            engine=engine,
            columns=res.columns,
            rows=res.rows,
            row_count=res.row_count,
            truncated=res.truncated,
            pii_masked_columns=res.pii_masked_columns,
            execution_ms=res.execution_ms,
        )
