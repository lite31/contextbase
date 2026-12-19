# Compile terms from four tables

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

Auto Ontology 5d5a7cb0 inspects MiniPG and DuckDB and maps their physical columns to business terms without a separate YAML model. The browser screenshots show the compiled tables and the relationship between notes and labels.

![Auto Ontology generates four terms, connects notes to labels in the graph, and maps Station SLA Summary to DuckDB columns.](../ao-ontology-compilation.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 10 s | Auto Ontology Data view (`http://127.0.0.1:3200/data`) showing both `app` (`public`: `note_labels`, `station_notes`, `station_targets`) and `contextbase` (`main`: `station_sla_summary`) connectors expanded. | Both Postgres and DuckDB connectors discovered with zero glue code. |
| `02.png` | 12 s | The compilation finished successfully. The exported bindings show a generated term for each table before any semantic input. | This run named the term for `note_labels` **Incident Label**. Names can vary. |
| `03.png` | 12 s | Auto Ontology Exploration graph (`/exploration`, Data Objects view at 50% zoom) showing all 4 tables and the inferred `station_notes` to `note_labels` relationship edge. | Exploration graph connects tables and inferred relationships. |
| `04.png` | 12 s | `Station SLA Summary` term detail panel showing its `station_sla_summary` entity binding and mapped physical column attributes (`Actual Departures`, `Delta`, `SLA Status`, and `Station Code`). | Compiled term detail maps business concepts to physical DuckDB columns. |

## Reproduce the demo

Follow the [Auto Ontology setup](../README.md#auto-ontology-and-mcp). Pause before applying semantic input. If the tables are already compiled, inspect them without compiling again.

1. Sign in with `AO_ADMIN_EMAIL` and `AO_ADMIN_PASSWORD`. Open [Data](http://127.0.0.1:3200/data) and expand both connections.
2. Select `station_sla_summary` in DuckDB and `station_targets`, `station_notes`, and `note_labels` in Postgres. Enable compilation in **Settings → Management**. When it finishes, check the four terms in the [Business Glossary](http://127.0.0.1:3200/terms). Record the name bound to `note_labels` for [demo 8](../ao-semantic-grounding/README.md).
3. Open [Exploration](http://127.0.0.1:3200/exploration). In **Data Objects**, look for the link between `station_notes` and `note_labels`.
4. Return to the glossary. Open the term bound to `station_sla_summary` to inspect the physical columns and descriptions.

## Capture and cleanup

Frames 1, 3, and 4 show an existing catalog in Chromium at device pixel ratio 1. Frame 2 shows `compilation.json` and `bindings.json` from the disposable model check. That check uses a real provider and can incur charges. Keep the compiled terms for demos 8 to 12. When you finish, close the browser and [stop the services](../../../README.md#stop-and-reset).
