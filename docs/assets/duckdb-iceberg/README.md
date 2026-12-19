# Replay the Amsterdam target change

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

Amsterdam Centraal exceeded its target on the schedule but missed it after cancellations. These terminal captures compare Iceberg snapshots with the local DuckDB summary.

![After cancellations, Amsterdam falls from 712 departures above target to 544 below. DuckDB counts match Iceberg.](../duckdb-iceberg.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | After batch 2, Iceberg has 1,678,417 rows including cancellations. The DuckDB summary shows 21,712 scheduled departures for `ASD`. | Amsterdam exceeds its target by 712. |
| `02.png` | 12 s | After the delete, Iceberg has 1,601,338 rows. The refreshed summary shows 20,456 departures for `ASD`. | Amsterdam misses its target by 544. |
| `03.png` | 12 s | `curl` lists the three Iceberg snapshot IDs from Unity Catalog REST metadata. `duckdb` queries `AT (VERSION => ...)` across snapshots (`820495`, `1678417`, `1601338`) and fails closed on unknown snapshot `999999999999`. | Pinned Iceberg snapshots reproduce every historical count and fail closed on invalid IDs. |
| `04.png` | 12 s | `rollup_rows` matches `live_iceberg_rows` for all five stations. Targets, deltas, and status come from `station_sla_summary`. | This query checks departure counts. [Demo 3](../duckdb-ui-offline-evidence/README.md) reads targets independently from Postgres. |

## Reproduce the demo

Start [MiniPG and Unity Catalog](../../../README.md#start-minipg-and-unity-catalog). No provider key is needed. If the lab is already seeded, skip to [Inspect the snapshots](#inspect-the-snapshots), because the commands below replace note labels and recreate all three Iceberg tables.

### Pause after the second batch

```bash
task data:download
task data:seed-pg
task data:seed-uc
task data:batch1
task data:batch2
```

[Open DuckDB](../README.md#open-duckdb-directly) and capture the Amsterdam row for frame 1:

```sql
SELECT station_code, actual_departures, target_departures, delta, sla_status
FROM contextbase.main.station_sla_summary
WHERE station_code = 'ASD';

SELECT count(*) AS total_rows FROM uc.default.services;
```

Exit DuckDB with `.exit`. In the terminal, remove the 77,079 cancelled departures and refresh the summary:

```bash
task data:delete-cancelled
```

Reopen DuckDB and repeat the Amsterdam query for frame 2. Run `SELECT count(*) FROM uc.default.services;` to confirm 1,601,338 departures remain.

### Inspect the snapshots

1. Fetch the three Iceberg snapshot IDs in the terminal:
	```bash
	curl -fsS -H "Authorization: Bearer $(cat data/uc/etc/conf/token.txt)" \
		http://127.0.0.1:8083/api/2.1/unity-catalog/iceberg/v1/catalogs/contextbase/namespaces/default/tables/services \
		| python3 -c "import json,sys; print([s['snapshot-id'] for s in json.load(sys.stdin)['metadata']['snapshots']])"
	```
2. In [DuckDB](../README.md#open-duckdb-directly), replace `<snap1>`, `<snap2>`, and `<snap3>` with the IDs in commit order. The last query fails because snapshot `999999999999` does not exist.
	```sql
	SELECT 'batch1' AS stage, count(*) AS rows FROM uc.default.services AT (VERSION => <snap1>)
	UNION ALL
	SELECT 'batch2', count(*) FROM uc.default.services AT (VERSION => <snap2>)
	UNION ALL
	SELECT 'post_delete', count(*) FROM uc.default.services AT (VERSION => <snap3>);

	SELECT count(*) FROM uc.default.services AT (VERSION => 999999999999);
	```
3. To reproduce frame 1 after a full seed, replace `<snap2>` with the second ID. Compare the result with the current summary above.
	```sql
	SELECT station_code, count(*) AS actual_departures, target_departures,
	       count(*) - target_departures AS delta
	FROM uc.default.services AT (VERSION => <snap2>)
	JOIN pg.station_targets USING (station_code)
	WHERE station_code = 'ASD' AND target_month = DATE '2025-03-01'
	GROUP BY station_code, target_departures;
	```
4. Compare the current Iceberg count with the local summary for each station. The counts match on all five rows.
	```sql
	SELECT r.station_code, r.actual_departures AS rollup_rows,
	       count(*) AS live_iceberg_rows, r.target_departures, r.delta, r.sla_status
	FROM contextbase.main.station_sla_summary r
	JOIN uc.default.services s USING (station_code)
	GROUP BY ALL
	ORDER BY r.target_departures DESC;
	```

## Capture and cleanup

The captured queries used DuckDB 1.5.5 and `curl` against Unity Catalog Iceberg REST. Keep the bearer token out of terminal output. The snapshot queries are read-only. Leave the post-delete data in place for demos 3 to 12. When you finish, [stop the services](../../../README.md#stop-and-reset).
