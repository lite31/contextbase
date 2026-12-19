# Inspect the three local stores

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

One MiniPG instance holds the application tables and Unity Catalog metadata in separate databases. These terminal captures show the catalog access check, the database names, and the DuckDB attachments.

![Unity Catalog rejects an anonymous request, then lists the catalog for an authenticated client. MiniPG and DuckDB list their databases.](../foundation.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 8 s | An anonymous `curl` request to `/api/2.1/unity-catalog/catalogs` returns `HTTP 401 Unauthorized`. | Unity Catalog rejects requests without a token. |
| `02.png` | 10 s | The authenticated Unity Catalog CLI lists `contextbase` through Varlock and Podman Compose. | The same catalog is visible to an authenticated client. |
| `03.png` | 10 s | `psql` lists `app` and `unitycatalog` in `pg_database`. | The two databases share a MiniPG instance. |
| `04.png` | 10 s | Direct `duckdb` attaches MiniPG `app` (`pg`) and Unity Catalog Iceberg (`uc`) and runs `SHOW DATABASES;`. | DuckDB federates Postgres and Iceberg in one session. |

## Reproduce the demo

Start [MiniPG and Unity Catalog](../../../README.md#start-minipg-and-unity-catalog). Use the [seeded dataset](../../../README.md#seed-the-railway-data) so the `contextbase` catalog exists. Prepare the [DuckDB session](../README.md#open-duckdb-directly) with `iceberg` and `postgres` installed. No provider key is needed.

1. Send an anonymous request and confirm HTTP `401`:
	```bash
	curl -i http://127.0.0.1:8083/api/2.1/unity-catalog/catalogs
	```
2. List `contextbase` with the authenticated Unity Catalog CLI (`bin/uc`):
	```bash
	COMPOSE_DISABLE_ENV_FILE=1 varlock run --inject vars --filter '!@sensitive' -- podman compose exec -T unitycatalog \
		/exec/uc.sh cli catalog list --output jsonPretty
	```
3. List both databases inside `data/contextbase.pgdb` with `psql`:
	```bash
	minipg exec data/contextbase.pgdb -d app -- \
		psql -X -c "SELECT datname FROM pg_database WHERE datname IN ('app', 'unitycatalog') ORDER BY 1;"
	```
4. Attach `contextbase`, `pg`, and `uc` in DuckDB `1.5.5` and list all databases:
	```bash
	UC_TOKEN="$(cat data/uc/etc/conf/token.txt)" \
		minipg run data/contextbase.pgdb -d app -- \
		duckdb -init data/duckdb-init.sql data/contextbase.duckdb -c "SHOW DATABASES;"
	```

## Capture and cleanup

The commands use `curl`, `bin/uc` inside `contextbase-uc`, `psql`, and DuckDB 1.5.5. Keep the token from the ignored `data/uc/etc/conf/token.txt` out of the output. The checks create no temporary tables, attributes, or containers. Leave the services running for demos 2 to 6, or run `task uc:down && task pg:stop`.
