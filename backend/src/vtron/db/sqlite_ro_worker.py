"""Isolated SQLite read-only worker subprocess (python -I -m vtron.db.sqlite_ro_worker).

Runs inside a scrubbed-env, isolated-mode child process so:
- Malicious paths (UNC, ADS, symlinks, NTFS junctions, V-TRON install/data dirs) fail closed.
- SQLite opens via percent-encoded POSIX `file:///...?mode=ro` URI (never load_extension).
- PRAGMA query_only=ON + trusted_schema=OFF + default-deny set_authorizer() lock down execution.
- Long-running queries (e.g. >5s recursive CTEs) are hard-killed by the parent via proc.kill()
  without ever blocking or freezing FastAPI.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from vtron.config import child_process_env
from vtron.db.sql_ast_guard import MAX_ALLOWED_LIMIT, validate_and_bound_readonly_sql
from vtron.errors import ErrorCode, VtronError

MAX_RESULT_BYTES = 16 * 1024  # 16 KB cap
DEFAULT_TIMEOUT_S = 5.0
_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

_ALLOWED_SQLITE_FUNCS: frozenset[str] = frozenset(
    {
        "ABS",
        "AVG",
        "COALESCE",
        "COUNT",
        "CURRENT_DATE",
        "CURRENT_TIME",
        "CURRENT_TIMESTAMP",
        "DATE",
        "DATETIME",
        "GROUP_CONCAT",
        "IFNULL",
        "IIF",
        "INSTR",
        "LENGTH",
        "LIKE",
        "LOWER",
        "LTRIM",
        "MAX",
        "MIN",
        "NULLIF",
        "REPLACE",
        "ROUND",
        "RTRIM",
        "SUBSTR",
        "SUBSTRING",
        "SUM",
        "TIME",
        "TOTAL",
        "TRIM",
        "TYPEOF",
        "UNICODE",
        "UPPER",
    }
)

_DEFAULT_PII_COL_RE = re.compile(
    r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|ssn|social[_-]?security|"
    r"credit[_-]?card|card[_-]?num|cvv|email|phone|mobile|dob|birth|address|bearer)"
)

_VALUE_PII_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}\b"), "Bearer [REDACTED]"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        "[REDACTED_JWT]",
    ),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED_CARD]"),
)


def _is_reparse_or_symlink(path: str) -> bool:
    try:
        if os.path.islink(path):
            return True
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _reject_db_path(msg: str) -> VtronError:
    return VtronError(
        ErrorCode.DB_PATH_FORBIDDEN,
        msg,
        "Supply an explicit local SQLite file path outside V-TRON's install and data directories.",
        retryable=False,
    )


def _is_within_dir(target_real: str, blocked_real: str) -> bool:
    t_norm = os.path.normcase(target_real)
    b_norm = os.path.normcase(blocked_real)
    try:
        return os.path.commonpath([t_norm, b_norm]) == b_norm
    except ValueError:
        return False


def validate_sqlite_db_path(
    raw_path: str,
    *,
    blocked_dirs: list[str] | None = None,
) -> tuple[str, str]:
    """Validate SQLite target path strictly and return (real_path, percent_encoded_ro_uri)."""
    if not raw_path or not isinstance(raw_path, str):
        raise _reject_db_path("SQLite database path must be a non-empty string.")
    if "\x00" in raw_path:
        raise _reject_db_path("SQLite database path contains NUL byte.")
    if raw_path.startswith("\\\\") or raw_path.startswith("//"):
        raise _reject_db_path("UNC network paths are forbidden for SQLite targets.")
    if raw_path.lower().startswith("file:"):
        raise _reject_db_path("Raw file: URIs are forbidden; supply a plain local file path.")

    # Reject NTFS Alternate Data Streams (any ':' other than Windows drive prefix 'C:')
    if os.name == "nt":
        if len(raw_path) >= 2 and raw_path[1] == ":" and raw_path[0].isalpha():
            rest = raw_path[2:]
            if ":" in rest:
                raise _reject_db_path("NTFS Alternate Data Streams (:) are forbidden.")
        elif ":" in raw_path:
            raise _reject_db_path("NTFS Alternate Data Streams (:) are forbidden.")
    elif ":" in raw_path:
        raise _reject_db_path("Colons are forbidden in SQLite database paths.")

    # Walk every existing ancestor segment BEFORE realpath to reject symlinks & NTFS junctions
    norm_abs = os.path.abspath(raw_path)
    drive, tail = os.path.splitdrive(norm_abs)
    parts = [p for p in re.split(r"[\\/]+", tail) if p]
    cur = f"{drive}{os.sep}" if drive else os.sep
    for part in parts:
        if part in {".", ".."}:
            raise _reject_db_path("Traversal segments are forbidden in SQLite path.")
        cur = os.path.join(cur, part)
        if os.path.lexists(cur) and _is_reparse_or_symlink(cur):
            raise _reject_db_path("Symlinks and NTFS junctions are forbidden in SQLite path.")

    try:
        real_path = os.path.realpath(norm_abs, strict=True)
    except OSError as exc:
        raise _reject_db_path("SQLite database file does not exist or cannot be resolved.") from exc

    if _is_reparse_or_symlink(real_path) or not os.path.isfile(real_path):
        raise _reject_db_path("SQLite path must resolve to a regular non-link file.")

    # Self-defending blocklist: always block V-TRON repo root & data/ dir + caller-supplied dirs
    # backend/src/vtron/db/sqlite_ro_worker.py -> parents[4] is repo root
    repo_root = Path(__file__).resolve().parents[4]
    all_blocked: list[str] = [str(repo_root), str(repo_root / "data")]
    if blocked_dirs:
        all_blocked.extend(blocked_dirs)
    for bd in all_blocked:
        if not bd:
            continue
        try:
            bd_real = os.path.realpath(bd, strict=False)
        except OSError:
            continue
        if _is_within_dir(real_path, bd_real):
            raise _reject_db_path(
                "Refusing to open SQLite file inside V-TRON install or data directory."
            )

    posix_path = Path(real_path).as_posix()
    encoded_path = quote(posix_path, safe="/:")
    if not encoded_path.startswith("/"):
        uri = f"file:///{encoded_path}?mode=ro"
    else:
        uri = f"file://{encoded_path}?mode=ro"
    return real_path, uri


def _make_readonly_authorizer() -> Any:
    def _authorizer(
        action: int,
        arg1: str | None,
        arg2: str | None,
        db_name: str | None,
        _trigger: str | None,
    ) -> int:
        if action in {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ}:
            return sqlite3.SQLITE_OK
        if hasattr(sqlite3, "SQLITE_RECURSIVE") and action == sqlite3.SQLITE_RECURSIVE:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            fn_name = (arg2 or "").strip().upper()
            if fn_name in _ALLOWED_SQLITE_FUNCS:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY

    return _authorizer


def _mask_value(val: Any) -> Any:
    if isinstance(val, bytes):
        return f"<BLOB {len(val)} bytes>"
    if isinstance(val, str):
        out = val[:500]
        for pat, repl in _VALUE_PII_PATTERNS:
            out = pat.sub(repl, out)
        return out
    return val


def _execute_in_worker(request: dict[str, Any]) -> dict[str, Any]:
    raw_path = str(request.get("db_path") or "")
    mode = str(request.get("mode") or "query")
    blocked_dirs = [str(d) for d in (request.get("blocked_dirs") or [])]
    extra_pii = {str(c).strip().lower() for c in (request.get("pii_mask_columns") or []) if c}
    limit = max(1, min(int(request.get("limit") or MAX_ALLOWED_LIMIT), MAX_ALLOWED_LIMIT))

    t0 = time.monotonic()
    _real_path, uri = validate_sqlite_db_path(raw_path, blocked_dirs=blocked_dirs)

    conn = sqlite3.connect(uri, uri=True, timeout=2.0, isolation_level=None)
    try:
        # Never call enable_load_extension(True)
        conn.execute("PRAGMA query_only = ON;")
        conn.execute("PRAGMA trusted_schema = OFF;")
        conn.set_authorizer(_make_readonly_authorizer())

        if mode == "introspect":
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name ASC LIMIT 200"
            )
            table_names = [str(r[0]) for r in cur.fetchall()]
            tables: list[dict[str, Any]] = []
            for tbl in table_names:
                safe_tbl = tbl.replace('"', '""')
                col_cur = conn.execute(f'SELECT * FROM "{safe_tbl}" LIMIT 0')  # noqa: S608
                cols = [str(desc[0]) for desc in (col_cur.description or [])]
                tables.append({"name": tbl, "columns": cols})
            return {
                "ok": True,
                "mode": "introspect",
                "tables": tables,
                "truncated": len(table_names) >= 200,
                "execution_ms": int((time.monotonic() - t0) * 1000),
            }

        raw_sql = str(request.get("sql") or "")
        validated = validate_and_bound_readonly_sql(raw_sql, dialect="sqlite", max_limit=limit)
        cur = conn.execute(validated.sql)
        columns = [str(desc[0]) for desc in (cur.description or [])]

        # Flag columns for PII masking based on AST-referenced names + explicit config + heuristic
        masked_indices: set[int] = set()
        masked_names: list[str] = []
        for idx, col in enumerate(columns):
            cl = col.lower()
            if cl in extra_pii or _DEFAULT_PII_COL_RE.search(cl):
                masked_indices.add(idx)
                masked_names.append(col)
        # If query references sensitive source columns directly even with an alias (e.g. SELECT
        # email AS e), flag those aliases conservatively when column count matches source refs.
        if any(
            c in extra_pii or _DEFAULT_PII_COL_RE.search(c) for c in validated.referenced_columns
        ) and not masked_indices:
            for idx, col in enumerate(columns):
                masked_indices.add(idx)
                masked_names.append(col)

        rows: list[list[Any]] = []
        truncated = False
        encoded_size = 0
        for row in cur:
            if len(rows) >= validated.limit_applied:
                truncated = True
                break
            cleaned_row = [
                "[REDACTED_PII]" if idx in masked_indices else _mask_value(val)
                for idx, val in enumerate(row)
            ]
            row_bytes = len(json.dumps(cleaned_row, separators=(",", ":")).encode("utf-8"))
            if encoded_size + row_bytes > MAX_RESULT_BYTES:
                truncated = True
                break
            encoded_size += row_bytes
            rows.append(cleaned_row)

        return {
            "ok": True,
            "mode": "query",
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "pii_masked_columns": masked_names,
            "execution_ms": int((time.monotonic() - t0) * 1000),
        }
    finally:
        conn.close()


@dataclass(frozen=True, slots=True)
class WorkerResult:
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    pii_masked_columns: list[str]
    execution_ms: int
    tables: list[dict[str, Any]]


def run_sqlite_worker_subprocess(
    *,
    db_path: str,
    mode: str = "query",
    sql: str = "",
    limit: int = MAX_ALLOWED_LIMIT,
    pii_mask_columns: list[str] | None = None,
    blocked_dirs: list[str] | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> WorkerResult:
    """Invoke sqlite_ro_worker in isolated mode (`-I`) with scrubbed env & hard .kill()."""
    if mode == "query":
        # Validate AST before even spawning child process (fast fail!)
        validate_and_bound_readonly_sql(sql, dialect="sqlite", max_limit=limit)

    payload = json.dumps(
        {
            "db_path": db_path,
            "mode": mode,
            "sql": sql,
            "limit": limit,
            "pii_mask_columns": pii_mask_columns or [],
            "blocked_dirs": blocked_dirs or [],
        },
        separators=(",", ":"),
    )

    scrubbed_env = child_process_env()
    # Use -I (isolated mode) + -m to run vtron.db.sqlite_ro_worker cleanly without env leaks
    cmd = [sys.executable, "-I", "-m", "vtron.db.sqlite_ro_worker"]
    proc = subprocess.Popen(  # noqa: S603
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=scrubbed_env,
    )
    try:
        stdout_data, stderr_data = proc.communicate(input=payload, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.communicate()
        raise VtronError(
            ErrorCode.DB_QUERY_FORBIDDEN,
            f"SQLite read-only query exceeded {timeout_s:.1f}s limit and was terminated.",
            "Simplify the query or add an indexed WHERE filter.",
            retryable=False,
        ) from exc

    if not stdout_data.strip():
        err_hint = (stderr_data or "empty output").strip()[:240]
        raise VtronError(
            ErrorCode.DB_PATH_FORBIDDEN,
            f"SQLite worker exited unexpectedly ({proc.returncode}): {err_hint}",
            "Verify the SQLite path and retry.",
            retryable=False,
        )

    try:
        data = json.loads(stdout_data)
    except ValueError as exc:
        raise VtronError(
            ErrorCode.DB_QUERY_FORBIDDEN,
            "SQLite worker returned malformed output.",
            retryable=False,
        ) from exc

    if not data.get("ok"):
        raw_code = str(data.get("error_code") or ErrorCode.DB_QUERY_FORBIDDEN.value)
        try:
            code = ErrorCode(raw_code)
        except ValueError:
            code = ErrorCode.DB_QUERY_FORBIDDEN
        raise VtronError(
            code,
            str(data.get("message") or "SQLite read-only worker rejected request."),
            retryable=False,
        )

    return WorkerResult(
        columns=[str(c) for c in (data.get("columns") or [])],
        rows=list(data.get("rows") or []),
        row_count=int(data.get("row_count") or 0),
        truncated=bool(data.get("truncated")),
        pii_masked_columns=[str(c) for c in (data.get("pii_masked_columns") or [])],
        execution_ms=int(data.get("execution_ms") or 0),
        tables=list(data.get("tables") or []),
    )


def main() -> None:
    try:
        raw_in = sys.stdin.read(64 * 1024)
        request = json.loads(raw_in)
        result = _execute_in_worker(request)
        sys.stdout.write(json.dumps(result, separators=(",", ":")))
    except VtronError as exc:
        sys.stdout.write(
            json.dumps(
                {
                    "ok": False,
                    "error_code": exc.error_code.value,
                    "message": exc.message,
                },
                separators=(",", ":"),
            )
        )
        sys.exit(1)
    except Exception as exc:
        sys.stdout.write(
            json.dumps(
                {
                    "ok": False,
                    "error_code": ErrorCode.DB_QUERY_FORBIDDEN.value,
                    "message": f"{type(exc).__name__}: {str(exc)[:240]}",
                },
                separators=(",", ":"),
            )
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
