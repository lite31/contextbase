# Check the station notes in DuckDB

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

Inspect the five stations and six notes in a DuckDB notebook. Then check the results against the source tables. Frames 1 to 3 are browser screenshots. Frame 4 shows terminal output.

![DuckDB shows one confirmed closure among three keyword matches and counts Amsterdam once despite its two labels.](../duckdb-ui-offline-evidence.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 10 s | Live `duckdb -ui` browser session displaying the March 2025 `station_sla_summary` table for all five megastations (`UT`, `ASD`, `SHL`, `RTD`, `EHV`). | Live DuckDB UI inspecting the materialized SLA summary. |
| `02.png` | 10 s | Of six notes, three match the keyword. Only note 1 has a `track_closure` label. | A cancelled plan and a closure elsewhere also match the keyword. |
| `03.png` | 12 s | DuckDB joins Iceberg departures to MiniPG targets and labels for five stations. | Amsterdam has two labels but only one row with 20,456 departures. |
| `04.png` | 12 s | The read-only DuckDB session prints `sla_variance` for all five stations and `ALL_EVIDENCE_CHECKS_PASSED`. | All 12 checks pass without a provider key. |

## Reproduce the demo

Use the [seeded lab](../../../README.md#seed-the-railway-data) and [prepare the DuckDB startup file](../README.md#open-duckdb-directly). No provider key is needed.

Launch the DuckDB UI directly from the shell:

```bash
UC_TOKEN="$(cat data/uc/etc/conf/token.txt)" \
	minipg run data/contextbase.pgdb -d app -- \
	duckdb -init data/duckdb-init.sql data/contextbase.duckdb -ui
```

Use the notebook to inspect the results:

1. Expand `contextbase`, `pg`, and `uc`. Inspect the local summary for frame 1.
	```sql
	SELECT station_code, station_name, target_month, actual_departures,
	       target_departures, delta, sla_status, avg_delay_min
	FROM contextbase.main.station_sla_summary;
	```
2. For frame 2, compare the keyword matches on notes 1, 2, and 3 with the confirmed closure on note 1.
	```sql
	SELECT n.note_id, n.station_code,
	       regexp_matches(n.body, '(?i)\bclos(ed|ure|e)\b') AS keyword_hit,
	       (l.note_id IS NOT NULL) AS confirmed_closure,
	       l.probability, left(n.body, 85) AS excerpt
	FROM pg.station_notes n
	LEFT JOIN pg.note_labels l
	  ON l.note_id = n.note_id AND l.label = 'track_closure'
	ORDER BY n.note_id;
	```
3. For frame 3, count departures and group labels separately before joining. None of the five stations meets its target exactly. [`exec/check-evidence.sql`](../../../exec/check-evidence.sql) also handles ties and zero departures.
	```sql
	WITH station_departures AS (
	    SELECT st.station_code, st.station_name, t.target_month, count(*) AS actual_departures
	    FROM uc.default.services s
	    JOIN uc.default.stations st USING (station_code)
	    JOIN pg.station_targets t
	      ON t.station_code = s.station_code AND t.target_month = date_trunc('month', s.service_date)::DATE
	    GROUP BY st.station_code, st.station_name, t.target_month
	), station_labels AS (
	    SELECT n.station_code, list(DISTINCT l.label ORDER BY l.label) AS affirmative_labels
	    FROM pg.station_notes n JOIN pg.note_labels l USING (note_id) GROUP BY n.station_code
	)
	SELECT st.station_code, st.station_name, t.target_month, sd.actual_departures, t.target_departures,
	       sd.actual_departures - t.target_departures AS delta,
	       CASE WHEN sd.actual_departures < t.target_departures THEN 'missed' ELSE 'exceeded' END AS sla_status,
	       coalesce(sl.affirmative_labels, []) AS affirmative_labels
	FROM pg.station_targets t
	JOIN uc.default.stations st USING (station_code)
	LEFT JOIN station_departures sd USING (station_code, target_month)
	LEFT JOIN station_labels sl USING (station_code)
	ORDER BY t.target_departures DESC, st.station_code;
	```

You can paste [`exec/check-evidence.sql`](../../../exec/check-evidence.sql) into another cell and run `SELECT * FROM sla_variance;`. The script recomputes departures from Iceberg independently of the summary. For frame 4, close the notebook and exit DuckDB with Ctrl-C or `.exit` to release the file lock. Then run the checks in the terminal:

```bash
UC_TOKEN="$(cat data/uc/etc/conf/token.txt)" \
	minipg run data/contextbase.pgdb -d app -- \
	duckdb -readonly -bail -init data/duckdb-init.sql data/contextbase.duckdb -f exec/check-evidence.sql
```

Compare the last row with the [expected evidence summary](../../../README.md#query-across-minipg-unity-catalog-and-duckdb).

## Capture and cleanup

Frames 1 to 3 used `agent-browser` in Chromium at `1680 × 1120` and device pixel ratio 1. When you finish the terminal check, [stop the services](../../../README.md#stop-and-reset).
