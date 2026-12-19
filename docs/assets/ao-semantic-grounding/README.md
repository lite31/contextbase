# Compare answers before and after adding a glossary

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

Compare the SQL before and after adding the glossary. Both answers return the same five station totals because MiniPG stores only affirmative labels. Only the second query applies the `probability > 0.7` rule explicitly. An absent label can mean a negative or an unsettled verdict. Live answers can vary.

![After the glossary update, the model filters labels above 0.7 probability and groups them by station before joining.](../ao-semantic-grounding.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | The baseline MCP answer aggregates labels for each station without filtering on probability. | The rows alone cannot tell you which threshold the model used. |
| `02.png` | 10 s | The first run creates a prompt and two glossary entries and sets the `Incident Label` description. The repeat finds all four unchanged. | Repeating the operation creates no duplicates. |
| `03.png` | 12 s | **Semantic Input** shows the prompt and the definitions for `affirmative note label` and `targeted station`. | The prompt asks the model to group labels by station before joining. |
| `04.png` | 14 s | For the same question, the SQL filters on `n.probability > 0.7` and groups by station before the left join. | Amsterdam appears once with 20,456 departures and both labels. |

## Reproduce the demo

Use [compiled tables](../ao-ontology-compilation/README.md) and a [connected MCP session](../ao-agent-discovery-mcp/README.md#connect-mcpc). Record the baseline before applying semantic input. If you already applied it, use frame 1 as the baseline rather than deleting your settings.

1. Auto Ontology executes each statement on one connector. Include the three ungrouped MiniPG rows from the offline seed in the DuckDB question. Send only data you can share with your provider.
	```bash
	question="For each targeted station, show March 2025 total departures, SLA status and any affirmative note labels. Query station_sla_summary in DuckDB. Use the following MiniPG export as an inline VALUES table in the same SQL statement. Return station_code, actual_departures, sla_status and affirmative_note_labels (comma-separated text or 'none').
	station_code,note_id,label,probability
	ASD,4,severe_weather,0.95
	ASD,4,staffing_shortage,0.93
	UT,1,track_closure,0.96
	"
	mcpc --timeout 180 --json @contextbase tools-call ask_question question:="$question"
	```
2. Check the generated term for `note_labels` before applying [`config/semantic-input.json`](../../../config/semantic-input.json). The script requires an exact name match. If the name differs from `Note Label`, set `terms[0].name` in your disposable copy to the generated name. Apply the settings twice.
	```bash
	varlock run --inject vars --filter AO_APP_PORT,AO_ADMIN_EMAIL,AO_ADMIN_PASSWORD -- python3 -sE scripts/semantic_input.py
	varlock run --inject vars --filter AO_APP_PORT,AO_ADMIN_EMAIL,AO_ADMIN_PASSWORD -- python3 -sE scripts/semantic_input.py
	```
3. Check **Glossary** and **Custom Prompts** in [Semantic Input](http://127.0.0.1:3200/settings/semantic-input). Check the term description in the [Business Glossary](http://127.0.0.1:3200/terms).
4. Repeat the `mcpc` command with the same `$question`. Inspect the SQL for the strict cutoff and check for five distinct stations totaling 96,510 departures.

## Capture and cleanup

Frames 1, 2, and 4 show `cross-before.json`, `grounding.json`, and `cross-after.json` from one disposable model check. That check matches the term name in memory. `jq` displays the question, SQL, and rows. Frame 3 shows the same settings in a separate Chromium session. Only the server and ingestion containers need `DEFAULT_MODELS_API_KEY`.

Confirm the second run reports `exists` or `unchanged`. Keep the settings for demos 9 to 12. When you finish, close the browser and [stop the services](../../../README.md#stop-and-reset).
