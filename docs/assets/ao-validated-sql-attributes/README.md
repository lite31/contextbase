# Validate and reuse a departure metric

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

Define departure attainment as actual departures divided by the target, expressed as a percentage. Validate the formula on **Station SLA Summary** in the web app. Then retrieve the same formula over MCP.

![Auto Ontology rejects an unknown column and accepts the corrected formula. MCP returns departure attainment for five stations.](../ao-validated-sql-attributes.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | Live Auto Ontology **Create New SQL Attribute** modal rejecting `SELECT station_code, ROUND(100.0 * nonexistent_col / target_departures, 2) ...` with `"SQL references columns the catalog does not have: nonexistent_col"` and **Create** disabled. | Invalid SQL fails live validation before it can be saved. |
| `02.png` | 12 s | Live Auto Ontology modal after fixing the column to `actual_departures`. Live validation reports `"SQL is valid."` and enables **Create** for `departure_attainment_pct`. | Validated metric expression passes against `main.station_sla_summary`. |
| `03.png` | 12 s | `mcpc` `get_term_sql_attributes` and `get_sql_attribute` return the saved `departure_attainment_pct` expression, description, and owning term (**Station SLA Summary**) over MCP. | External agents discover the single governed SQL formula over MCP. |
| `04.png` | 14 s | `mcpc` `ask_question` for March 2025 departure attainment executes the validated formula and returns exact percentages (`ASD` `97.41`, `EHV` `101.94`, `RTD` `92.59`, `SHL` `102.7`, `UT` `93.77`). | Natural-language queries execute the validated metric formula with zero drift. |

## Reproduce the demo

Use [compiled tables](../ao-ontology-compilation/README.md) and a [connected MCP session](../ao-agent-discovery-mcp/README.md#connect-mcpc). If `departure_attainment_pct` already exists, inspect it instead of creating or deleting it.

1. In the [Business Glossary](http://127.0.0.1:3200/terms), open **Station SLA Summary**. Choose **Create New SQL Attribute** and enter this query:
	```sql
	SELECT station_code, ROUND(100.0 * nonexistent_col / target_departures, 2) AS departure_attainment_pct
	FROM main.station_sla_summary
	```
2. Check that **Create** stays disabled. Replace `nonexistent_col` with `actual_departures`. Once the editor reports `SQL is valid.`, create `departure_attainment_pct`.
3. Replace `TERM_ID` with the ID of **Station SLA Summary** from `search_terms`. Use the returned ID for `departure_attainment_pct` in place of `ATTRIBUTE_ID`.
	```bash
	mcpc --json @contextbase tools-call get_term_sql_attributes term_id:='TERM_ID'
	mcpc --json @contextbase tools-call get_sql_attribute attr_id:='ATTRIBUTE_ID'
	```
4. Ask for the metric in plain English. Compare the SQL in the answer with the saved expression.
	```bash
	mcpc --timeout 180 --json @contextbase tools-call ask_question \
		question:="What was the departure attainment percentage for each targeted station in March 2025?"
	```

## Capture and cleanup

Frames 1 and 2 used `agent-browser` in Chromium at device pixel ratio 1 on `/terms?focus=aff6eda9-56c1-4952-a3fb-31b690d62be7` in the recorded deployment. Frames 3 and 4 show terminal output. The captured calls used `mcpc --timeout 180 --json @contextbase tools-call`.

Delete only the temporary `departure_attainment_pct` attribute in the UI or with `DELETE /api/sql-attributes/{attr_id}`. Run `get_term_sql_attributes` again to confirm no demo attribute remains. When you finish, close the browser and [stop the services](../../../README.md#stop-and-reset).
