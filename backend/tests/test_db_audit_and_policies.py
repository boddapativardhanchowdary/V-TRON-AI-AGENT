"""Tests for SQLite CHECK constraints, prod TTL trigger, audit hash chain, and FakeClock."""

from __future__ import annotations

import concurrent.futures
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from vtron.clock import FakeClock, format_utc_iso
from vtron.db.audit import AuditLogger
from vtron.db.engine import create_session_factory, create_vtron_engine, run_alembic_upgrade
from vtron.db.models import Environment, Project
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import AuditDecision, EnvironmentType
from vtron.security.prod_policy import assert_prod_not_expired


def test_env_check_constraints_and_prod_ttl_trigger(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    run_alembic_upgrade(db_path)
    engine = create_vtron_engine(db_path)
    sf = create_session_factory(engine)
    clock = FakeClock()
    now = clock.now_iso()
    pid = str(uuid.uuid4())

    with sf() as s:
        s.add(
            Project(
                id=pid,
                slug=f"p-{pid[:8]}",
                name="Check Test",
                status="active",
                default_browser="chromium",
                retention_days=30,
                max_run_cost_usd=2.0,
                created_at=now,
                updated_at=now,
            )
        )
        s.commit()

    # 1. Self-signed TLS rejected on qa
    with sf() as s:
        s.add(
            Environment(
                id=str(uuid.uuid4()),
                project_id=pid,
                name="qa-bad",
                env_type="qa",
                base_url="https://qa.example.com",
                allow_self_signed_tls=1,
                created_at=now,
                updated_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

    # 2. prod without prod_expires_at rejected by CHECK
    with sf() as s:
        s.add(
            Environment(
                id=str(uuid.uuid4()),
                project_id=pid,
                name="prod-bad",
                env_type="prod",
                base_url="https://prod.example.com",
                prod_read_only=1,
                allow_self_signed_tls=0,
                created_at=now,
                updated_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

    # 3. prod with >7d TTL rejected by SQLite trigger
    too_long = format_utc_iso(clock.now() + timedelta(days=8))
    with sf() as s:
        s.add(
            Environment(
                id=str(uuid.uuid4()),
                project_id=pid,
                name="prod-too-long",
                env_type="prod",
                base_url="https://prod.example.com",
                prod_read_only=1,
                allow_self_signed_tls=0,
                prod_authorized_at=now,
                prod_expires_at=too_long,
                created_at=now,
                updated_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

    # 4. prod invalid non-ISO date rejected by julianday() IS NULL trigger
    with sf() as s:
        s.add(
            Environment(
                id=str(uuid.uuid4()),
                project_id=pid,
                name="prod-bad-date",
                env_type="prod",
                base_url="https://prod.example.com",
                prod_read_only=1,
                allow_self_signed_tls=0,
                prod_authorized_by="Lead",
                prod_authorization_statement="Approved read-only test",
                prod_authorized_at="invalid-date",
                prod_expires_at="also-invalid",
                created_at=now,
                updated_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

    # 5. prod valid <=7d accepted, then expires via FakeClock
    valid_exp = format_utc_iso(clock.now() + timedelta(days=7))
    with sf() as s:
        s.add(
            Environment(
                id=str(uuid.uuid4()),
                project_id=pid,
                name="prod-ok",
                env_type="prod",
                base_url="https://prod.example.com",
                prod_read_only=1,
                allow_self_signed_tls=0,
                prod_authorized_by="Lead SDET",
                prod_authorization_statement="Authorized read-only QA intake.",
                prod_authorized_at=now,
                prod_expires_at=valid_exp,
                created_at=now,
                updated_at=now,
            )
        )
        s.commit()

    assert_prod_not_expired(
        env_type=EnvironmentType.PROD,
        prod_expires_at=valid_exp,
        prod_revoked_at=None,
        clock=clock,
    )
    clock.advance(timedelta(days=8))
    with pytest.raises(VtronError) as exc_info:
        assert_prod_not_expired(
            env_type=EnvironmentType.PROD,
            prod_expires_at=valid_exp,
            prod_revoked_at=None,
            clock=clock,
        )
    assert exc_info.value.error_code == ErrorCode.PROD_AUTH_EXPIRED
    engine.dispose()


def test_audit_concurrent_hash_chain_triggers_and_no_cascade(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    run_alembic_upgrade(db_path)
    engine = create_vtron_engine(db_path)
    sf = create_session_factory(engine)
    clock = FakeClock()
    audit = AuditLogger(engine, clock)
    pid = str(uuid.uuid4())
    now = clock.now_iso()

    with sf() as s:
        s.add(
            Project(
                id=pid,
                slug=f"a-{pid[:8]}",
                name="Audit Proj",
                status="active",
                default_browser="chromium",
                retention_days=30,
                max_run_cost_usd=2.0,
                created_at=now,
                updated_at=now,
            )
        )
        s.commit()

    def write_one(i: int) -> str:
        return audit.append(
            project_id=pid,
            actor="system",
            event_type=f"test.ev.{i}",
            decision=AuditDecision.INFO,
            metadata={"i": i},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(write_one, range(24)))

    verify = audit.verify_chain()
    assert verify.valid is True
    assert verify.total_events == 24

    # UPDATE and DELETE blocked by triggers
    with engine.connect() as conn:
        with pytest.raises(Exception, match="append-only"):
            conn.exec_driver_sql("UPDATE audit_events SET actor = 'tampered' WHERE seq = 1")
        with pytest.raises(Exception, match="append-only"):
            conn.exec_driver_sql("DELETE FROM audit_events WHERE seq = 1")

    # Deleting project preserves all audit_events rows (NO ON DELETE CASCADE)
    with sf() as s:
        proj = s.get(Project, pid)
        assert proj is not None
        s.delete(proj)
        s.commit()

    anchor = audit.export_anchor()
    assert anchor.total_events == 24
    assert audit.verify_chain().valid is True
    engine.dispose()


def test_composite_fks_and_vault_hex_length_checks(tmp_path: Path) -> None:
    from vtron.db.models import AnalysisSnapshot, CredentialVaultEntry

    db_path = tmp_path / "fk.db"
    run_alembic_upgrade(db_path)
    engine = create_vtron_engine(db_path)
    sf = create_session_factory(engine)
    clock = FakeClock()
    now = clock.now_iso()
    p1 = str(uuid.uuid4())
    p2 = str(uuid.uuid4())
    e1 = str(uuid.uuid4())

    with sf() as s:
        for pid in (p1, p2):
            s.add(
                Project(
                    id=pid,
                    slug=f"p-{pid[:8]}",
                    name=f"P-{pid[:4]}",
                    status="active",
                    default_browser="chromium",
                    retention_days=30,
                    max_run_cost_usd=2.0,
                    created_at=now,
                    updated_at=now,
                )
            )
        s.flush()
        s.add(
            Environment(
                id=e1,
                project_id=p1,
                name="local",
                env_type="local",
                base_url="http://127.0.0.1:5000",
                created_at=now,
                updated_at=now,
            )
        )
        s.commit()

    # Cross-project composite FK splice on credential_vault_entries rejected
    with sf() as s:
        s.add(
            CredentialVaultEntry(
                id=str(uuid.uuid4()),
                project_id=p2,
                environment_id=e1,  # belongs to p1!
                handle_label="stolen",
                account_role="standard",
                secret_blob_ciphertext="aa",
                iv_hex="0" * 24,
                auth_tag_hex="0" * 32,
                kdf_salt_hex="0" * 64,
                aad_version=1,
                key_version=1,
                is_dedicated_test_account=1,
                created_at=now,
                updated_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

    # Bad iv_hex length rejected by SQLite CHECK
    with sf() as s:
        s.add(
            CredentialVaultEntry(
                id=str(uuid.uuid4()),
                project_id=p1,
                environment_id=e1,
                handle_label="badiv",
                account_role="standard",
                secret_blob_ciphertext="aa",
                iv_hex="0011",
                auth_tag_hex="0" * 32,
                kdf_salt_hex="0" * 64,
                aad_version=1,
                key_version=1,
                is_dedicated_test_account=1,
                created_at=now,
                updated_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

    # Cross-project composite FK splice on analysis_snapshots rejected
    with sf() as s:
        s.add(
            AnalysisSnapshot(
                id=str(uuid.uuid4()),
                project_id=p2,
                environment_id=e1,  # belongs to p1!
                connection_status="connected",
                created_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()
    engine.dispose()
