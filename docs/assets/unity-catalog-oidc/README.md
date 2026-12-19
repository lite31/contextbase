# Verify the Unity Catalog reader

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

These terminal captures show what happens when the host revokes `SELECT` while DuckDB still has the table attached. The lab runs one Postgres-backed Unity Catalog OSS `v0.7.0` instance with OpenID Connect (OIDC) authentication and live revocation.

![An authenticated reader counts 1,601,338 services. After revocation, the same DuckDB connection receives HTTP 403.](../unity-catalog-oidc.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | The wrong audience returns HTTP 401. A valid exchange yields a token for `contextbase-reader@example.invalid`. Reading `tariffs` returns HTTP 403. | Authentication alone does not grant table access. |
| `02.png` | 14 s | The reader counts 1,601,338 services. After the host revokes `SELECT`, both the governed query and a direct query on the open DuckDB connection return HTTP 403. | The reader loses access without reconnecting. |
| `03.png` | 14 s | The full run ends with `ALL_UC_READER_CHECKS_PASSED`. | The reader checks permissions, SQL, snapshots, and the audit log. |
| `04.png` | 10 s | `podman ps -a` and `podman network ls` confirm zero leftover disposable OIDC issuer containers, reader containers, or `--internal` networks. | All disposable OIDC and reader containers cleaned up automatically. |

## What the reader checks

Unity Catalog uses `server.authorization=enable` on `127.0.0.1:8083`. Version `0.7.0` issues no storage credentials for `file://` tables. Catalog grants alone cannot prevent direct file reads, so the lab also restricts the reader's filesystem and SQL.

- [`exec/uc/uc_runner.py`](../../../exec/uc/uc_runner.py) generates a temporary RSA-2048 key and starts an OIDC issuer at `http://127.0.0.1:8084` for audience `contextbase`. [`exec/uc/uc_check.py`](../../../exec/uc/uc_check.py) serves discovery metadata and public keys.
- The runner grants `USE CATALOG` on `contextbase`, `USE SCHEMA` on `default`, and `SELECT` on `stations` and `services`. It removes `SELECT` on `tariffs`. In the recorded lab, `tariffs` had no reader grants. DuckDB discovered only `services` (1,601,338 rows) and `stations` (578 rows).
- The container mounts only the two allowed directories under `data/store/__unitystorage/tables/` read-only. The `tariffs` directory is absent. Podman uses an `--internal` network and `--read-only`, `--cap-drop=all`, `--security-opt=no-new-privileges`, and `--http-proxy=false`.
- [`exec/uc/uc_reader.py`](../../../exec/uc/uc_reader.py) checks the SQL syntax tree against a `sqlglot` allowlist. A common table expression can shadow a restricted name if it reads only allowed tables. The reader rejects `read_parquet` and `iceberg_scan` before DuckDB runs them.
- `AT (VERSION => <snapshot_id>)` returns 820,495 rows for batch 1 and 1,601,338 after cancellations. An unknown ID fails. After revocation, both governed and direct queries on the open connection fail with HTTP `403`.
- Before dispatch, the reader writes an unbuffered JSON Lines (JSONL) audit record. If logging fails, the query stops. The captured run produced 12 records in a file with mode `0600`, without tokens, SQL text, or result rows.

## Reproduce the demo

Start with the [seeded lab](../../../README.md#seed-the-railway-data), Podman, and `openssl`. No provider key is needed. **Warning:** The runner reapplies the grants above on exit and does not restore custom grants. Run [the automated check](../../../README.md#verify-the-unity-catalog-reader) or build [`exec/uc/Containerfile.uc-reader`](../../../exec/uc/Containerfile.uc-reader) directly for capture:

```bash
varlock run --inject vars --filter DUCKDB_VERSION -- \
	sh -ec 'podman build --build-arg DUCKDB_VERSION -f exec/uc/Containerfile.uc-reader -t "localhost/contextbase-uc-reader:$DUCKDB_VERSION" exec/uc'
```

1. Run the host runner. It performs the exchanges illustrated by the redacted `curl` excerpts in frame 1. It revokes `SELECT` through the permissions API while the reader waits on the same connection.
	```bash
	log_dir=$(mktemp -d)
	varlock run --inject vars --filter 'UC_*,DUCKDB_VERSION' -- \
		sh -ec 'python3 -sE exec/uc/uc_runner.py "localhost/contextbase-uc-reader:$DUCKDB_VERSION"' \
		>"$log_dir/reader.stdout" 2>"$log_dir/reader.stderr"
	```
2. Inspect the revocation lines for frame 2. Then inspect the full log for frame 3. Snapshot IDs vary between seeds.
	```bash
	grep -E 'authenticated|allowed uc.default.services|after REVOKE' "$log_dir/reader.stderr"
	cat "$log_dir/reader.stderr" "$log_dir/reader.stdout"
	```
3. Check the remaining containers and networks for frame 4.
	```bash
	podman ps -a --format "{{.Names}} {{.Status}}"
	podman network ls --format "{{.Name}}"
	```

## Capture and cleanup

The runner restores `SELECT` and removes its own issuer, reader, and internal network. Confirm none remain in the listings. Remove the two logs and their temporary directory after capture. Never record private keys or tokens. Stop the lab with `task uc:down && task pg:stop`.
