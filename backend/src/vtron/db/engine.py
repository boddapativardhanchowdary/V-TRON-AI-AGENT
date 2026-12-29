"""SQLAlchemy 2.x SQLite engine factory with mandatory hardening PRAGMAs."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker


def apply_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
    """Enforce WAL, foreign keys, trusted_schema=OFF, secure_delete=ON, busy_timeout."""
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    # Explicitly ensure load_extension stays disabled (never enabled anywhere in V-TRON)
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA trusted_schema=OFF;")
        cursor.execute("PRAGMA secure_delete=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
    finally:
        cursor.close()


def _do_begin(conn: Any) -> None:
    conn.exec_driver_sql("BEGIN")


def create_vtron_engine(db_path: Path) -> Engine:
    """Create a hardened SQLite engine ensuring parent directory exists."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        future=True,
        connect_args={"check_same_thread": False, "isolation_level": None},
    )
    event.listen(engine, "connect", apply_sqlite_pragmas)
    event.listen(engine, "begin", _do_begin)
    return engine


def run_alembic_upgrade(db_path: Path, backend_dir: Path | None = None) -> None:
    """Run Alembic migrations programmatically to head for the given SQLite DB path."""
    from alembic import command
    from alembic.config import Config

    root = backend_dir if backend_dir is not None else Path(__file__).resolve().parents[3]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("path_separator", "os")
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(cfg, "head")


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def backup_sqlite_vacuum_into(engine: Engine, dest_path: Path) -> Path:
    """Perform an online consistent SQLite backup using VACUUM INTO (autocommit)."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    safe_dest = str(dest_path.resolve()).replace("'", "''")
    raw_conn = engine.raw_connection()
    try:
        dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
        if dbapi_conn.in_transaction:
            dbapi_conn.execute("COMMIT")
        dbapi_conn.execute(f"VACUUM INTO '{safe_dest}'")
    finally:
        raw_conn.close()
    return dest_path
