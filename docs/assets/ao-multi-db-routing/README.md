# Compare results from DuckDB and Postgres

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

Auto Ontology chooses a database with `resolve_connector_for_sql`. Inspect the SQL for each answer. Then compare the five station rows that [`scripts/compare.py`](../../../scripts/compare.py) joins by station code.

![DuckDB returns missed targets and Postgres returns note labels. Python combines the results into five station rows.](../ao-multi-db-routing.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | `mcpc` `ask_question` for missed departure targets routes to DuckDB (`main.station_sla_summary`) and returns `UT` (`-1930`), `ASD` (`-544`), and `RTD` (`-1259`) along with the executed SQL. | Rollup questions route automatically to DuckDB. |
| `02.png` | 12 s | `mcpc` `ask_question` for affirmative note labels routes to Postgres (`public.station_notes` joined with `public.note_labels`) and returns `UT` (`track_closure`) and `ASD` (`severe_weather`, `staffing_shortage`) with executed SQL. | Shift-note questions route automatically to Postgres. |
| `03.png` | 12 s | `python3 -sE scripts/compare.py --mcp-session @contextbase --notes` prints `transport=mcpc session=@contextbase` on stderr and all 5 sorted stations matching `exec/check-evidence.sql`. | Multi-engine MCP output reconciles cleanly with offline DuckDB evidence. |

## Reproduce the demo

Use the [Auto Ontology setup](../README.md#auto-ontology-and-mcp) with [semantic input](../ao-semantic-grounding/README.md) and a [connected MCP session](../ao-agent-discovery-mcp/README.md#connect-mcpc).

1. Ask a DuckDB-routed question through `mcpc`:
	```bash
	mcpc --json @contextbase tools-call ask_question \
		question:="Which stations missed their March 2025 departure target and by how many departures? Return station_code, actual_departures, target_departures, delta, and sla_status."
	```
2. Ask a Postgres-routed question through `mcpc`:
	```bash
	mcpc --json @contextbase tools-call ask_question \
		question:="Which affirmative note labels were reported for each station in station_notes and note_labels? Return station_code and label."
	```
3. Ask for the joined comparison. Check that the script reports `transport=mcpc session=@contextbase` on stderr. The script can also use the web API if the session is unavailable.
	```bash
	varlock run --inject vars --filter AO_APP_PORT,AO_ADMIN_EMAIL,AO_ADMIN_PASSWORD -- python3 -sE scripts/compare.py --mcp-session @contextbase --notes
	```

## Capture and cleanup

These terminal captures show read-only queries. Check the results against the [offline station totals](../../../README.md#compare-the-stations) and [published labels](../../../README.md#read-the-station-notes). No demo objects need removal. When you finish, [stop the services](../../../README.md#stop-and-reset).
