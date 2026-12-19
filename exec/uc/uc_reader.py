"""Container-side Unity Catalog Iceberg OIDC reader, AST gate, and fail-closed audit logger.

Design: top-level imports stay stdlib-only so host scripts (exec/uc/uc_runner.py) and offline
unit tests (exec/uc/uc_governance_test.py) import shared constants and audit helpers without
installing duckdb or sqlglot on the host. Inside Containerfile.uc-reader, this module enforces
the Phase 4 governance contract: RFC 8693 OIDC token exchange, closed sqlglot AST allowlist,
live Iceberg REST authorization, AT (VERSION => ...) snapshot pinning, and unbuffered 0600
JSONL audit logging before DuckDB execution.
"""

from __future__ import annotations

import functools
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# Checklist: match the host in UC to the network alias in start_oidc_issuer.
# Keep AUDIT_LOG under the writable mount in run_isolated_reader. Both are in uc_runner.py.
READER = "contextbase-reader@example.invalid"
UC = "http://uc:8080"
CONTROL = f"{UC}/api/1.0/unity-control"
ICEBERG_API = f"{UC}/api/2.1/unity-catalog/iceberg"
AUDIT_LOG = Path("/var/log/contextbase-uc/audit.jsonl")


class UnexpectedStatus(RuntimeError):
    """Raised when a Unity Catalog HTTP call returns an unexpected status code."""

    def __init__(self, url: str, expected: int, actual: int) -> None:
        super().__init__(f"{url}: expected HTTP {expected}, got {actual}")
        self.status = actual
        self.url = url


class ReaderAuthenticationError(RuntimeError):
    """Raised when OIDC token exchange or SCIM identity verification fails."""


class UnsupportedCatalogSQL(ValueError):
    """Raised when SQL violates the closed AST allowlist or catalog scope."""


# Return a JSON object for the expected status. A denial check expects 403,
# so even a successful 200 response must raise UnexpectedStatus in that case.
def request(
    url: str,
    *,
    token: str | None = None,
    form: dict[str, str] | None = None,
    status: int = 200,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data: bytes | None = None
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urlencode(form).encode()
    try:
        response = urlopen(Request(url, data=data, headers=headers), timeout=15)
    except HTTPError as exc:
        response = exc
    with response:
        if response.code != status:
            raise UnexpectedStatus(url, status, response.code)
        parsed = json.load(response)
        if not isinstance(parsed, dict):
            raise UnexpectedStatus(url, status, response.code)
        return parsed


# Pass only audit metadata. Values go straight to the log without redaction.
def build_audit_record(
    *,
    turn_id: str,
    tables: list[str] | tuple[str, ...],
    authorization: str,
    duckdb_dispatched: bool,
    snapshot_id: int | None = None,
    event: str | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "turn_id": turn_id,
        "principal": READER,
        "tables": list(tables),
        "authorization": authorization,
        "duckdb_dispatched": duckdb_dispatched,
    }
    if snapshot_id is not None:
        record["snapshot_id"] = snapshot_id
    if event is not None:
        record["event"] = event
    return record


# Append one JSON line without buffering. A short write raises OSError.
# The mode applies only at creation. verify_audit_log checks the file's actual mode.
def append_audit(record: dict[str, Any], path: Path = AUDIT_LOG) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "ab", buffering=0) as audit:
        line = (json.dumps(record, separators=(",", ":")) + "\n").encode()
        if audit.write(line) != len(line):
            raise OSError("Incomplete UC audit record")


# Teacher: the issuer's ID token identifies the reader. Unity Catalog issues
# a separate access token for Iceberg. Return it only after SCIM /Me confirms
# the reader's email, so the checks run as the intended user.
def exchange_reader_token(subject_token: str) -> str:
    if not subject_token:
        raise ReaderAuthenticationError("Missing OIDC subject token")
    try:
        exchange = request(
            f"{CONTROL}/auth/tokens",
            form={
                "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
                "subject_token_type": "urn:ietf:params:oauth:token-type:id_token",
                "subject_token": subject_token,
            },
        )
    except UnexpectedStatus as exc:
        if exc.status in (401, 403):
            raise ReaderAuthenticationError(str(exc)) from exc
        raise
    token = exchange.get("access_token")
    if not isinstance(token, str) or not token:
        raise ReaderAuthenticationError("Unity Catalog did not issue a reader access token")
    me = request(f"{CONTROL}/scim2/Me", token=token)
    if not any(email.get("value") == READER for email in me.get("emails", [])):
        raise ReaderAuthenticationError(f"Unity Catalog did not authenticate as {READER}")
    return token


@functools.lru_cache(maxsize=1)
def _allowed_ast_nodes() -> frozenset[type[Any]]:
    from sqlglot import exp

    return frozenset(
        {
            exp.Select,
            exp.Union,
            exp.Intersect,
            exp.Except,
            exp.Subquery,
            exp.With,
            exp.CTE,
            exp.From,
            exp.Join,
            exp.Table,
            exp.TableAlias,
            exp.Alias,
            exp.Star,
            exp.Column,
            exp.Identifier,
            exp.Literal,
            exp.Null,
            exp.Boolean,
            exp.Paren,
            exp.Distinct,
            exp.Where,
            exp.Group,
            exp.Having,
            exp.Order,
            exp.Ordered,
            exp.Limit,
            exp.Offset,
            exp.EQ,
            exp.NEQ,
            exp.LT,
            exp.LTE,
            exp.GT,
            exp.GTE,
            exp.And,
            exp.Or,
            exp.Not,
            exp.Is,
            exp.In,
            exp.Between,
            exp.Exists,
            exp.Like,
            exp.ILike,
            exp.Add,
            exp.Sub,
            exp.Mul,
            exp.Div,
            exp.Mod,
            exp.Neg,
            exp.Count,
            exp.Sum,
            exp.Avg,
            exp.Min,
            exp.Max,
        }
    )


# Pass 1: check the syntax tree. FROM and JOIN can name a table or a subquery.
def _validate_ast(query: Any) -> None:
    from sqlglot import exp

    allowed = _allowed_ast_nodes()
    for node in query.walk():
        if type(node) not in allowed:
            raise UnsupportedCatalogSQL(f"Unsupported SQL node: {type(node).__name__}")
        if isinstance(node, exp.With) and node.recursive:
            raise UnsupportedCatalogSQL("Recursive CTEs are not supported")
        if isinstance(node, (exp.From, exp.Join)) and not isinstance(
            node.this, (exp.Table, exp.Subquery)
        ):
            raise UnsupportedCatalogSQL("Expected a catalog table or subquery")


# Pass 2: qualify physical tables in place and return their distinct names.
# A local CTE name refers to its query, not to a table to check in Unity Catalog.
def _qualify_catalog_tables(query: Any, catalog: str, schema: str) -> list[str]:
    from sqlglot import exp
    from sqlglot.optimizer.scope import traverse_scope

    # Track occurrences separately. Two references to one table can belong to different scopes.
    remaining = {id(table) for table in query.find_all(exp.Table)}
    tables: set[str] = set()
    for scope in traverse_scope(query):
        ctes = {name.lower() for name in scope.cte_sources if name.isascii()}
        # selected_sources omits SEMI/ANTI JOIN inputs; scope.tables covers every table ref.
        for table in scope.tables:
            if id(table) not in remaining:
                continue
            remaining.remove(id(table))
            if not all(
                isinstance(part, exp.Identifier)
                and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", part.name)
                for part in table.parts
            ) or set(table.args) - {"this", "db", "catalog", "alias"}:
                raise UnsupportedCatalogSQL(
                    "Expected a plain catalog table name, not a file or table function"
                )
            name = table.name.lower()
            if not table.catalog and not table.db and name in ctes:
                continue
            table_catalog = (table.catalog or catalog).lower()
            table_schema = (table.db or schema).lower()
            # Why: accept both the real Unity Catalog name and the lab's `uc` DuckDB alias
            # (from config/duckdb/init.sql.tmpl), then rewrite both to the attached catalog name.
            if table_catalog not in (catalog, "uc") or table_schema != schema:
                raise UnsupportedCatalogSQL(
                    f"Only {catalog}.{schema} tables are allowed, got {table_catalog}.{table_schema}.{name}"
                )
            table.set("catalog", exp.to_identifier(catalog, quoted=True))
            table.set("db", exp.to_identifier(schema, quoted=True))
            table.set("this", exp.to_identifier(name, quoted=True))
            tables.add(name)

    if remaining:
        raise UnsupportedCatalogSQL("Unresolved table reference in SQL")
    return sorted(tables)


# Pass 3: rewrite a single-table SELECT query to pin an Iceberg snapshot via AT (VERSION => ...).
def _pin_snapshot(
    query: Any,
    rendered: str,
    tables: list[str],
    catalog: str,
    schema: str,
    snapshot_id: int,
) -> str:
    from sqlglot import exp

    # Why: sqlglot 26.12.1 stores the FROM clause under `"from"` (not `"from_"`), and DuckDB's
    # `AT (VERSION => ...)` syntax attaches to one unambiguous table expression.
    source = query.args.get("from")
    if (
        not isinstance(query, exp.Select)
        or len(tables) != 1
        or not isinstance(source, exp.From)
        or not isinstance(source.this, exp.Table)
        or query.args.get("joins")
    ):
        raise UnsupportedCatalogSQL("Snapshot pinning requires a single-table SELECT query")
    qualified = f'"{catalog}"."{schema}"."{tables[0]}"'
    if rendered.count(qualified) != 1:
        raise UnsupportedCatalogSQL("Ambiguous table reference for snapshot pinning")
    return rendered.replace(qualified, f"{qualified} AT (VERSION => {snapshot_id})", 1)


# Return the SQL to execute and the sorted, distinct table names to authorize.
# This step checks query structure only. execute_governed checks current grants.
def resolve_uc_sql(
    sql: str,
    *,
    catalog: str,
    schema: str,
    snapshot_id: int | None = None,
) -> tuple[str, list[str]]:
    from sqlglot import ErrorLevel, exp, parse
    from sqlglot.errors import SqlglotError

    if snapshot_id is not None and (
        isinstance(snapshot_id, bool) or not isinstance(snapshot_id, int) or snapshot_id <= 0
    ):
        raise UnsupportedCatalogSQL("snapshot_id must be a positive integer")

    try:
        statements = parse(sql, read="duckdb")
        if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.SetOperation)):
            raise UnsupportedCatalogSQL("Expected one read-only SELECT query")
        query = statements[0]
        _validate_ast(query)
        tables = _qualify_catalog_tables(query, catalog, schema)
        rendered = query.sql(
            dialect="duckdb", unsupported_level=ErrorLevel.RAISE, comments=False
        )
        if snapshot_id is not None:
            rendered = _pin_snapshot(query, rendered, tables, catalog, schema, snapshot_id)
        return rendered, tables
    except SqlglotError as exc:
        raise UnsupportedCatalogSQL(f"Could not parse SQL: {exc}") from None


def iceberg_table(
    token: str,
    name: str,
    *,
    catalog: str,
    schema: str,
    status: int = 200,
) -> dict[str, Any]:
    return request(
        f"{ICEBERG_API}/v1/catalogs/{catalog}/namespaces/{schema}/tables/{name}",
        token=token,
        status=status,
    )


# Check each table against Iceberg on every call, even on a reused connection.
# The host can revoke access between two queries in the same session.
def execute_governed(
    conn: Any,
    token: str,
    sql: str,
    *,
    turn_id: str,
    catalog: str,
    schema: str,
    snapshot_id: int | None = None,
) -> list[tuple[Any, ...]]:
    tables: list[str] = []
    authorization = "error"
    try:
        rewritten, tables = resolve_uc_sql(
            sql, snapshot_id=snapshot_id, catalog=catalog, schema=schema
        )
        for name in tables:
            iceberg_table(token, name, catalog=catalog, schema=schema)
        authorization = "allowed"
    except UnsupportedCatalogSQL:
        authorization = "rejected"
        raise
    except UnexpectedStatus as exc:
        if exc.status == 403:
            authorization = "denied"
        raise
    finally:
        # Record the decision even on rejection. Keep this write before execute:
        # a failed write must stop dispatch. An allowed record does not prove success.
        record = build_audit_record(
            turn_id=turn_id,
            tables=tables,
            authorization=authorization,
            duckdb_dispatched=authorization == "allowed",
            snapshot_id=snapshot_id,
        )
        append_audit(record)

    rows: list[tuple[Any, ...]] = conn.execute(rewritten).fetchall()
    # Only a completed snapshot read gets a second record with the same turn ID.
    if snapshot_id is not None:
        append_audit(
            build_audit_record(
                turn_id=turn_id,
                tables=tables,
                authorization="allowed",
                duckdb_dispatched=True,
                snapshot_id=snapshot_id,
                event="iceberg_read",
            )
        )
    return rows


# Attach `catalog` read-only to an open DuckDB 1.5.5 connection via Unity Catalog Iceberg REST.
def attach_iceberg(conn: Any, token: str, *, catalog: str) -> None:
    conn.execute("LOAD iceberg")
    conn.execute("CREATE SECRET uc_iceberg (TYPE iceberg, TOKEN $1)", [token])
    conn.execute(
        f"ATTACH '{catalog}' AS {catalog} "
        f"(TYPE iceberg, ENDPOINT '{ICEBERG_API}', SECRET uc_iceberg, READ_ONLY)"
    )
