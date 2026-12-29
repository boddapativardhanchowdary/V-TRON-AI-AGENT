"""Strict sqlglot AST single-SELECT allowlist guard (zero regex validation) ([PY-06])."""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from vtron.errors import ErrorCode, VtronError

MAX_ALLOWED_LIMIT = 50
_SUPPORTED_DIALECTS: frozenset[str] = frozenset({"sqlite", "postgres", "mysql"})

_ALLOWED_FUNCTIONS_BY_DIALECT: dict[str, frozenset[str]] = {
    "sqlite": frozenset(
        {
            "ABS",
            "AVG",
            "CASE",
            "CAST",
            "COALESCE",
            "COUNT",
            "CURRENT_DATE",
            "CURRENT_TIME",
            "CURRENT_TIMESTAMP",
            "DATE",
            "DATETIME",
            "GROUP_CONCAT",
            "IF",
            "IFNULL",
            "IIF",
            "INSTR",
            "LENGTH",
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
            "TRIM",
            "TYPEOF",
            "UPPER",
            "UNICODE",
        }
    ),
    "postgres": frozenset(
        {
            "ABS",
            "AVG",
            "BTRIM",
            "CASE",
            "CAST",
            "CEIL",
            "CEILING",
            "CHAR_LENGTH",
            "COALESCE",
            "CONCAT",
            "CONCAT_WS",
            "COUNT",
            "CURRENT_DATE",
            "CURRENT_TIME",
            "CURRENT_TIMESTAMP",
            "DATE_TRUNC",
            "EXTRACT",
            "FLOOR",
            "LENGTH",
            "LOWER",
            "LTRIM",
            "MAX",
            "MIN",
            "NOW",
            "NULLIF",
            "REPLACE",
            "ROUND",
            "RTRIM",
            "STRING_AGG",
            "SUBSTR",
            "SUBSTRING",
            "SUM",
            "TRIM",
            "TRY_CAST",
            "UPPER",
        }
    ),
    "mysql": frozenset(
        {
            "ABS",
            "AVG",
            "CASE",
            "CAST",
            "CEIL",
            "CEILING",
            "CHAR_LENGTH",
            "COALESCE",
            "CONCAT",
            "CONCAT_WS",
            "COUNT",
            "CURRENT_DATE",
            "CURRENT_TIME",
            "CURRENT_TIMESTAMP",
            "DATE",
            "EXTRACT",
            "FLOOR",
            "GROUP_CONCAT",
            "IF",
            "IFNULL",
            "LENGTH",
            "LOWER",
            "LTRIM",
            "MAX",
            "MIN",
            "NOW",
            "NULLIF",
            "REPLACE",
            "ROUND",
            "RTRIM",
            "SUBSTR",
            "SUBSTRING",
            "SUM",
            "TIME",
            "TRIM",
            "UPPER",
        }
    ),
}

_FORBIDDEN_NODE_NAMES: tuple[str, ...] = (
    "Alter",
    "Attach",
    "Command",
    "Copy",
    "Create",
    "Delete",
    "Detach",
    "Drop",
    "Explain",
    "Grant",
    "Insert",
    "Into",
    "LoadData",
    "Lock",
    "Merge",
    "Pragma",
    "Refresh",
    "Revoke",
    "Set",
    "Show",
    "Transaction",
    "TruncateTable",
    "Update",
    "Use",
)

_FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, name)
    for name in _FORBIDDEN_NODE_NAMES
    if hasattr(exp, name) and isinstance(getattr(exp, name), type)
)

# SQL comparison/predicate/arithmetic operators inheriting from exp.Func in sqlglot 30.x
_SAFE_STRUCTURAL_FUNC_NAMES: frozenset[str] = frozenset(
    {
        "ADD",
        "AND",
        "BETWEEN",
        "CAST",
        "CASE",
        "DIV",
        "EQ",
        "EXISTS",
        "EXTRACT",
        "GT",
        "GTE",
        "ILIKE",
        "IN",
        "IS",
        "LIKE",
        "LT",
        "LTE",
        "MOD",
        "MUL",
        "NEG",
        "NEQ",
        "NOT",
        "OR",
        "PAREN",
        "STAR",
        "SUB",
        "TRYCAST",
        "TRY_CAST",
    }
)


@dataclass(frozen=True, slots=True)
class ValidatedSqlQuery:
    sql: str
    dialect: str
    limit_applied: int
    referenced_tables: tuple[str, ...]
    referenced_columns: tuple[str, ...]


def _reject_sql(msg: str) -> VtronError:
    return VtronError(
        ErrorCode.DB_QUERY_FORBIDDEN,
        msg,
        "Submit a single read-only SELECT statement using only standard read-only functions.",
        retryable=False,
    )


def _func_canonical_name(node: exp.Expression | exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).strip().upper()
    if isinstance(node, exp.Func):
        try:
            sql_name = node.sql_name()
            if sql_name:
                return str(sql_name).strip().upper()
        except Exception:
            pass
    return type(node).__name__.upper()


def _extract_limit_value(limit_node: exp.Expression | None) -> int | None:
    if limit_node is None:
        return None
    expr = getattr(limit_node, "expression", None)
    if isinstance(expr, exp.Literal) and expr.is_int:
        try:
            return int(expr.this)
        except (TypeError, ValueError):
            return None
    return None


def validate_and_bound_readonly_sql(
    raw_sql: str,
    *,
    dialect: str = "sqlite",
    max_limit: int = MAX_ALLOWED_LIMIT,
    allowed_schemas: tuple[str, ...] | None = None,
) -> ValidatedSqlQuery:
    """Parse with sqlglot and enforce a strict single-SELECT read-only AST allowlist."""
    d = dialect.strip().lower()
    if d not in _SUPPORTED_DIALECTS:
        raise _reject_sql(f"Unsupported SQL dialect: {d!r}.")
    if not raw_sql or not raw_sql.strip():
        raise _reject_sql("SQL query cannot be empty.")
    if "\x00" in raw_sql:
        raise _reject_sql("SQL query contains NUL byte.")
    if len(raw_sql) > 4000:
        raise _reject_sql("SQL query exceeds 4,000 character cap.")

    bounded_limit = max(1, min(int(max_limit), MAX_ALLOWED_LIMIT))

    try:
        statements = sqlglot.parse(raw_sql, read=d)
    except ParseError as exc:
        raise _reject_sql(f"SQL failed AST parsing: {exc}") from exc

    non_empty = [s for s in statements if s is not None]
    if len(non_empty) != 1:
        raise _reject_sql(
            f"Exactly one SQL statement is allowed (parsed {len(non_empty)} statements)."
        )

    root = non_empty[0]
    if not isinstance(root, (exp.Select, exp.Union)):
        raise _reject_sql(f"Only SELECT/UNION statements are allowed (got {type(root).__name__}).")

    allowed_funcs = _ALLOWED_FUNCTIONS_BY_DIALECT[d]
    allowed_schemas_l = (
        frozenset(s.strip().lower() for s in allowed_schemas if s.strip())
        if allowed_schemas
        else frozenset()
    )

    referenced_tables: list[str] = []
    referenced_columns: list[str] = []
    cte_names: set[str] = set()

    for node in root.walk():
        if isinstance(node, _FORBIDDEN_NODE_TYPES):
            raise _reject_sql(f"Forbidden SQL AST construct: {type(node).__name__}.")

        if isinstance(node, exp.Select):
            if node.args.get("into") is not None:
                raise _reject_sql("SELECT ... INTO is forbidden.")
            if node.args.get("locks"):
                raise _reject_sql("Row-locking clauses (FOR UPDATE/SHARE) are forbidden.")

        if isinstance(node, exp.CTE):
            if node.alias:
                cte_names.add(node.alias.lower())
            if not isinstance(node.this, (exp.Select, exp.Union, exp.Subquery)):
                raise _reject_sql(
                    f"Modifying or non-SELECT CTEs are forbidden (got {type(node.this).__name__})."
                )

        if isinstance(node, exp.Anonymous):
            fn_name = _func_canonical_name(node)
            if fn_name not in allowed_funcs:
                raise _reject_sql(f"Function {fn_name!r} is not in read-only allowlist for {d}.")
        elif isinstance(node, exp.Func):
            fn_name = _func_canonical_name(node)
            type_name = type(node).__name__.upper()
            if (
                fn_name not in allowed_funcs
                and fn_name not in _SAFE_STRUCTURAL_FUNC_NAMES
                and type_name not in allowed_funcs
                and type_name not in _SAFE_STRUCTURAL_FUNC_NAMES
            ):
                raise _reject_sql(f"Function {fn_name!r} is not in read-only allowlist for {d}.")

        if isinstance(node, exp.Table):
            schema_name = (node.db or "").strip().lower()
            tbl_name = (node.name or "").strip().lower()
            if tbl_name and tbl_name not in cte_names:
                referenced_tables.append(f"{schema_name}.{tbl_name}" if schema_name else tbl_name)
            if allowed_schemas_l and schema_name and schema_name not in allowed_schemas_l:
                raise _reject_sql(
                    f"Schema {schema_name!r} is not in allowed_schemas for this connection."
                )

        if isinstance(node, exp.Column):
            col_name = (node.name or "").strip().lower()
            if col_name:
                referenced_columns.append(col_name)

    # Inject or clamp outer LIMIT strictly <= max_limit
    existing_limit = _extract_limit_value(root.args.get("limit"))
    if existing_limit is None or existing_limit > bounded_limit or existing_limit <= 0:
        root = root.limit(bounded_limit, copy=False)
        applied = bounded_limit
    else:
        applied = existing_limit

    safe_sql = root.sql(dialect=d)
    return ValidatedSqlQuery(
        sql=safe_sql,
        dialect=d,
        limit_applied=applied,
        referenced_tables=tuple(sorted(set(referenced_tables))),
        referenced_columns=tuple(sorted(set(referenced_columns))),
    )
