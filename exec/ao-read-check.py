# Design: runs inside localhost/auto-ontology via `task ao:diagnostics` (compose.ao.yaml)
# to verify Auto Ontology's connector registry can read both data/contextbase.duckdb and
# MiniPG readonly before starting pgvector or calling any LLM.

from __future__ import annotations

import os
import sys
from typing import Any
from urllib.parse import urlsplit

# Checklist: keep dialect keys and probe tables aligned with x-connection-strings in
# compose.ao.yaml, exec/07-duckdb-rollup.sql, and exec/01-pg-seed.sql.
QUERIES = {
    "duckdb": "select count(*) from station_sla_summary",
    "postgres": "select count(*) from station_targets",
}


# Strip any password embedded in `url` from connector exception text before printing to stdout.
def redact_password(message: str, url: str) -> str:
    password = urlsplit(url).password
    return message.replace(password, "[redacted]") if password else message


# Execute the dialect's probe query through an Auto Ontology connector, print its row count,
# and return the dialect name so main() can verify every expected dialect ran.
def report(connector: Any) -> str:
    query = QUERIES.get(connector.dialect)
    if query is None:
        raise ValueError(f"unsupported dialect: {connector.dialect!r}")
    print(connector.dialect, connector.execute(query).iloc[0, 0])
    return str(connector.dialect)


def main() -> int:
    # Use the same connector registry as the server. A direct database query
    # would skip Auto Ontology's connection string parsing and dialect selection.
    from auto_ontology.connectors.registry import (
        create_connector,
        parse_connection_strings,
    )

    failed = False
    seen: set[str] = set()
    for url in parse_connection_strings(os.environ.get("CONNECTION_STRINGS", "")):
        try:
            seen.add(report(create_connector(url)))
        except Exception as e:
            failed = True
            message = redact_password(str(e), url)
            print(url.split("://", 1)[0], "FAILED", f"{type(e).__name__}: {message}")
    missing = sorted(set(QUERIES) - seen)
    if missing:
        failed = True
        print("missing dialects:", ", ".join(missing))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
