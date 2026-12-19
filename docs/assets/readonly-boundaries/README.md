# Check read-only access to both databases

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

The Postgres `readonly` role can count station targets but cannot delete them. The diagnostic container counts rows in both stores without starting pgvector or calling a model.

![Postgres denies the delete. The diagnostic container counts five rows in DuckDB and five in Postgres.](../readonly-boundaries.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 10 s | As `readonly`, `psql` counts five targets. Postgres denies the `DELETE` inside a transaction and `psql` exits with code 1. | The permission error is the expected result. |
| `02.png` | 10 s | The disposable `diagnostics` container counts five rows in `station_sla_summary` and five in `station_targets`. | The reader uses a read-only DuckDB mount and a Postgres role. |

## Reproduce the demo

Start MiniPG, [seed the lab](../../../README.md#seed-the-railway-data), and [build the Auto Ontology images](../../../README.md#build-auto-ontology). No provider key is needed. The first frame tests the grants in [`exec/pg-readonly.sql`](../../../exec/pg-readonly.sql).

1. Check the `readonly` role in `psql`. Expect a count of `5` and a permission error. The second command uses a transaction so an unexpected grant cannot delete the targets.
	```bash
	minipg exec data/contextbase.pgdb -d app -- psql -X -c "SET ROLE readonly; SELECT count(*) FROM station_targets;"
	minipg exec data/contextbase.pgdb -d app -- psql -X -c "BEGIN; SET ROLE readonly; DELETE FROM station_targets; ROLLBACK;"
	```
2. Run [`exec/ao-read-check.py`](../../../exec/ao-read-check.py) in a disposable container. Expect `duckdb 5`, `postgres 5`, and exit code `0`.
	```bash
	COMPOSE_DISABLE_ENV_FILE=1 varlock run --inject vars --filter 'AO_*,PG_PORT,PG_DATABASE,PG_READER_PASSWORD,DUCKDB' -- podman compose -f compose.ao.yaml run --rm diagnostics
	```

## Capture and cleanup

Both frames show terminal output. `--rm` removes the diagnostic container on exit. If you only started MiniPG, run `task pg:stop`. Otherwise, follow [Stop and reset](../../../README.md#stop-and-reset).
