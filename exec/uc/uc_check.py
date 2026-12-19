"""Container entrypoint for the disposable local OIDC issuer and Phase 4 governance checks.

Design: separates the disposable OIDC HTTP server and Dutch Railways dataset verification harness
from the reusable governance library in exec/uc/uc_reader.py. Top-level imports stay stdlib-only
so host scripts (uc_runner.py) and offline unit tests (uc_governance_test.py) import dataset
constants and `verify_audit_log` without installing duckdb or sqlglot on the host.
"""

from __future__ import annotations

import json
import os
import signal
import stat
import sys
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from uc_reader import (
    AUDIT_LOG,
    READER,
    ReaderAuthenticationError,
    UnexpectedStatus,
    UnsupportedCatalogSQL,
    attach_iceberg,
    exchange_reader_token,
    execute_governed,
    iceberg_table,
)

# Checklist: uc_runner.py uses these table names for grants and mounts.
# If the seed changes, check the first batch against exec/05-uc-load-batch.sql
# and the final counts against exec/check-evidence.sql.
ALLOWED_TABLES = ("stations", "services")
RESTRICTED_TABLE = "tariffs"
EXPECTED_COUNTS = {"stations": 578, "services": 1601338}
EXPECTED_BATCH1_COUNT = 820495


# Serve OIDC discovery and the public RSA JWK on the host/port of `issuer` until stopped.
def serve_issuer(issuer: str, jwk: dict[str, Any]) -> None:
    # Let Podman stop the issuer without waiting for its shutdown timeout.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    parsed = urlsplit(issuer)
    if not parsed.hostname or parsed.port is None:
        raise ValueError(f"Expected issuer URL with host and port, got {issuer!r}")

    class Issuer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            data = {
                "/.well-known/openid-configuration": {
                    "issuer": issuer,
                    "jwks_uri": f"{issuer}/jwks",
                },
                "/jwks": {"keys": [jwk]},
            }.get(self.path)
            if data is None:
                self.send_error(404)
                return
            payload = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: Any) -> None:
            return

    with HTTPServer((parsed.hostname, parsed.port), Issuer) as server:
        server.serve_forever()


# Write human progress lines to stderr so stdout stays pure newline-delimited checkpoint JSON.
def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


# Pause and ask the host orchestrator (`uc_runner.py:run_isolated_reader`) to perform `name`.
# Writes `{"checkpoint": name}` to stdout and blocks until stdin returns `{"ok": true}`.
def checkpoint(name: str) -> None:
    print(json.dumps({"checkpoint": name}), flush=True)
    line = sys.stdin.readline()
    if not line or not json.loads(line).get("ok"):
        raise SystemExit(f"Host aborted checkpoint {name!r}")


@dataclass(repr=False)
class _Reader:
    conn: Any
    token: str
    catalog: str
    schema: str
    expected_turns: list[tuple[str, str, bool]] = field(default_factory=list)

    def execute(self, sql: str, tid: str, snapshot_id: int | None = None) -> list[tuple[Any, ...]]:
        return execute_governed(
            self.conn,
            self.token,
            sql,
            turn_id=tid,
            catalog=self.catalog,
            schema=self.schema,
            snapshot_id=snapshot_id,
        )

    def count(self, sql: str, snapshot_id: int | None = None) -> int:
        tid = str(uuid.uuid4())
        count = self.execute(sql, tid, snapshot_id)[0][0]
        self.expected_turns.append((tid, "allowed", True))
        return count

    def assert_denied(self, table: str, label: str) -> None:
        tid = str(uuid.uuid4())
        try:
            self.execute(f"SELECT count(*) FROM uc.{self.schema}.{table}", tid)
        except UnexpectedStatus as exc:
            if exc.status != 403:
                raise SystemExit(f"Expected HTTP 403 for {label}, got {exc.status}") from None
            log(f"{label}: HTTP 403 denied")
            self.expected_turns.append((tid, "denied", False))
        else:
            raise SystemExit(f"Expected HTTP 403 for {label}")


# Return the total record count. Check each expected decision by turn ID,
# the number of completed snapshot reads, file permissions, and the supplied forbidden strings.
def verify_audit_log(
    path: Path,
    expected_turns: list[tuple[str, str, bool]],
    forbidden: tuple[str, ...],
) -> int:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode != 0o600:
        raise SystemExit(f"Expected audit log mode 0600, got {oct(mode)}")
    raw_audit = path.read_text()
    for secret in forbidden:
        if secret in raw_audit:
            raise SystemExit(f"Audit log leaked forbidden content: {secret!r}")
    records = [json.loads(line) for line in raw_audit.splitlines() if line.strip()]
    by_turn = {r["turn_id"]: r for r in records if r.get("event") is None}
    for tid, auth, dispatched in expected_turns:
        rec = by_turn.get(tid)
        if not rec or rec["authorization"] != auth or rec["duckdb_dispatched"] != dispatched:
            raise SystemExit(f"Audit correlation mismatch for turn {tid}: {rec}")
    iceberg_reads = [r for r in records if r.get("event") == "iceberg_read"]
    # _verify_snapshots reads the first and last snapshots. The unknown ID
    # reaches DuckDB but must not produce a third completion record.
    if len(iceberg_reads) != 2:
        raise SystemExit(f"Expected 2 iceberg_read audit records, got {len(iceberg_reads)}")
    return len(records)


def _verify_oidc_and_isolation(
    subject_token: str, wrong_audience_token: str, tariffs_path: str
) -> str:
    try:
        exchange_reader_token(wrong_audience_token)
    except ReaderAuthenticationError:
        log("wrong-audience OIDC exchange rejected (HTTP 401)")
    else:
        raise SystemExit("Expected wrong-audience OIDC exchange to fail")

    token = exchange_reader_token(subject_token)
    log(f"OIDC exchange authenticated {READER}")

    if Path(tariffs_path).exists():
        raise SystemExit(f"Restricted tariffs path must not be mounted: {tariffs_path}")
    log("filesystem isolation verified: restricted tariffs directory is absent")
    return token


def _verify_catalog(reader: _Reader) -> None:
    discovered = [
        r[0]
        for r in reader.conn.execute(
            "SELECT table_name FROM duckdb_tables() "
            f"WHERE database_name = '{reader.catalog}' AND schema_name = '{reader.schema}' ORDER BY 1"
        ).fetchall()
    ]
    if discovered != sorted(ALLOWED_TABLES):
        raise SystemExit(f"Expected only {sorted(ALLOWED_TABLES)}, discovered {discovered}")
    log(f"DuckDB discovered allowed tables only: {discovered}")

    for table in ALLOWED_TABLES:
        count = reader.count(f"SELECT count(*) FROM uc.{reader.schema}.{table}")
        if count != EXPECTED_COUNTS[table]:
            raise SystemExit(f"{table}: expected {EXPECTED_COUNTS[table]}, got {count}")
        log(f"allowed uc.{reader.schema}.{table}: {count} rows")


def _verify_cte_shadowing(reader: _Reader) -> None:
    # Here tariffs names a local query over stations. Only the physical
    # tariffs table in _verify_restricted_table should trigger a denial.
    cte_count = reader.count(
        f"WITH {RESTRICTED_TABLE} AS (SELECT * FROM uc.{reader.schema}.stations) "
        f"SELECT count(*) FROM {RESTRICTED_TABLE}"
    )
    if cte_count != EXPECTED_COUNTS["stations"]:
        raise SystemExit(f"CTE shadowing failed: got {cte_count}")
    log(f"CTE shadowing allowed: {cte_count} rows")


def _verify_restricted_table(reader: _Reader) -> None:
    reader.assert_denied(RESTRICTED_TABLE, f"restricted uc.{reader.schema}.{RESTRICTED_TABLE}")
    iceberg_table(
        reader.token, RESTRICTED_TABLE, catalog=reader.catalog, schema=reader.schema, status=403
    )


def _verify_ast_gate(reader: _Reader) -> None:
    for bad_sql in (
        "SELECT count(*) FROM read_parquet('/tmp/leak.parquet')",
        "SELECT count(*) FROM iceberg_scan('/tmp/leak')",
    ):
        tid_ast = str(uuid.uuid4())
        try:
            reader.execute(bad_sql, tid_ast)
        except UnsupportedCatalogSQL as exc:
            reader.expected_turns.append((tid_ast, "rejected", False))
            log(f"AST gate rejected: {exc}")
        else:
            raise SystemExit(f"AST gate failed to reject: {bad_sql}")


def _verify_snapshots(reader: _Reader) -> None:
    sql = f"SELECT count(*) FROM uc.{reader.schema}.services"
    svc_meta = iceberg_table(reader.token, "services", catalog=reader.catalog, schema=reader.schema)
    snapshots = svc_meta.get("metadata", {}).get("snapshots", [])
    if len(snapshots) < 2:
        raise SystemExit(f"Expected at least 2 Iceberg snapshots on services, got {len(snapshots)}")
    first_snap = int(snapshots[0]["snapshot-id"])
    last_snap = int(snapshots[-1]["snapshot-id"])
    for snap_id, want in (
        (first_snap, EXPECTED_BATCH1_COUNT),
        (last_snap, EXPECTED_COUNTS["services"]),
    ):
        snap_count = reader.count(sql, snap_id)
        if snap_count != want:
            raise SystemExit(f"Snapshot {snap_id}: expected {want}, got {snap_count}")
        log(f"pinned AT (VERSION => {snap_id}): {snap_count} rows")

    try:
        reader.execute(sql, str(uuid.uuid4()), snapshot_id=999999999999)
    except Exception as exc:
        if "999999999999" not in str(exc):
            raise SystemExit(f"Unexpected error for unknown snapshot: {exc}") from None
        log("unknown snapshot 999999999999 failed closed")
    else:
        raise SystemExit("Expected unknown snapshot 999999999999 to fail")


def _verify_revocation(reader: _Reader) -> None:
    checkpoint("revoke-services")
    reader.assert_denied("services", "after REVOKE SELECT (governed)")
    # Why: query the already-attached DuckDB connection directly right after `REVOKE SELECT`
    # to prove the warm Iceberg session does not serve cached grants after revocation.
    try:
        reader.conn.execute(
            f'SELECT count(*) FROM "{reader.catalog}"."{reader.schema}"."services"'
        ).fetchall()
    except Exception as exc:
        if "403" not in str(exc):
            raise SystemExit(f"Expected warm DuckDB 403 after revoke, got: {exc}") from None
        log("after REVOKE SELECT (warm DuckDB direct): HTTP 403 denied")
    else:
        raise SystemExit("Expected warm DuckDB query to fail after REVOKE SELECT")


def run_check() -> None:
    import duckdb

    version = os.environ["DUCKDB_VERSION"]
    if duckdb.__version__ != version:
        raise SystemExit(f"Expected DuckDB {version}, got {duckdb.__version__}")

    init = json.loads(sys.stdin.readline())
    subject_token: str = init["subject_token"]
    wrong_audience_token: str = init["wrong_audience_token"]
    tariffs_path: str = init["tariffs_path"]
    catalog: str = init["catalog"]
    schema: str = init["schema"]

    token = _verify_oidc_and_isolation(subject_token, wrong_audience_token, tariffs_path)

    with duckdb.connect() as conn:
        attach_iceberg(conn, token, catalog=catalog)
        reader = _Reader(conn, token, catalog, schema)
        _verify_catalog(reader)
        _verify_cte_shadowing(reader)
        _verify_restricted_table(reader)
        _verify_ast_gate(reader)
        _verify_snapshots(reader)
        # Revoke last. The snapshot checks need SELECT on services, and the
        # host restores it only after the reader exits.
        _verify_revocation(reader)

    record_count = verify_audit_log(
        AUDIT_LOG,
        reader.expected_turns,
        (subject_token, token, "SELECT", "read_parquet", "iceberg_scan", "1601338", "820495"),
    )
    log(f"audit log verified: {record_count} records, mode 0600, zero leaks")


if __name__ == "__main__":
    try:
        match sys.argv[1:]:
            case ["issuer", issuer_url, jwk_json]:
                serve_issuer(issuer_url, json.loads(jwk_json))
            case ["check"]:
                run_check()
            case _:
                raise SystemExit("Usage: uc_check.py {issuer ISSUER JWK | check}")
    except (ReaderAuthenticationError, UnexpectedStatus, UnsupportedCatalogSQL) as exc:
        raise SystemExit(str(exc)) from None
