# Contextbase demos

Choose a GIF to watch a loop or open the demo title for a frame-by-frame guide, commands, and expected results. To run a demo, follow the [lab setup](../../README.md#prerequisites) and [Varlock instructions](../../README.md#configure-the-lab-with-varlock). Run commands from the lab directory with the default paths and ports.

## Local data and access checks

These demos need no provider key except for live Jev predictions. To watch Amsterdam fall below target during the seed, start with demo 2.

| # | What to try | Where to look | Watch |
| --- | --- | --- | --- |
| 1 | [Inspect the three stores](foundation/README.md) | MiniPG, Unity Catalog, and DuckDB in the terminal | [GIF · 38 s](foundation.gif) |
| 2 | [Replay Amsterdam's target change](duckdb-iceberg/README.md) | DuckDB and Iceberg snapshots | [GIF · 48 s](duckdb-iceberg.gif) |
| 3 | [Check the station notes](duckdb-ui-offline-evidence/README.md) | DuckDB notebook and terminal | [GIF · 44 s](duckdb-ui-offline-evidence.gif) |
| 4 | [Compare keyword matches with Jev](jev-classification/README.md) | Offline Python output and live predictions with `TYPESAFE_API_KEY` in Python and DuckDB | [GIF · 48 s](jev-classification.gif) |
| 5 | [Test read-only access](readonly-boundaries/README.md) | `psql` and the Auto Ontology diagnostic container | [GIF · 20 s](readonly-boundaries.gif) |
| 6 | [Revoke a reader's access](unity-catalog-oidc/README.md) | OpenID Connect (OIDC), Unity Catalog, and an open DuckDB session | [GIF · 50 s](unity-catalog-oidc.gif) |

## Auto Ontology and MCP

After [seeding the data](../../README.md#seed-the-railway-data), [build NVIDIA Auto Ontology](../../README.md#build-auto-ontology) and [start the stack](../../README.md#start-auto-ontology-and-mcp) with `DEFAULT_MODELS_API_KEY`. Stop at the web sign-in. Compile the tables in demo 7. Then [connect `mcpc`](ao-agent-discovery-mcp/README.md#connect-mcpc) for the terminal demos. Record the first answer in demo 8 before you apply the glossary.

| # | What to try | Where to look | Watch |
| --- | --- | --- | --- |
| 7 | [Compile terms from four tables](ao-ontology-compilation/README.md) | Web app, exported terms, and relationship graph | [GIF · 46 s](ao-ontology-compilation.gif) |
| 8 | [Compare answers before and after adding a glossary](ao-semantic-grounding/README.md) | Web settings and recorded MCP answers | [GIF · 48 s](ao-semantic-grounding.gif) |
| 9 | [Check which database answered each question](ao-multi-db-routing/README.md) | Generated SQL and the Python comparison | [GIF · 36 s](ao-multi-db-routing.gif) |
| 10 | [Connect an MCP client and inspect the catalog](ao-agent-discovery-mcp/README.md) | OAuth discovery and `mcpc` | [GIF · 46 s](ao-agent-discovery-mcp.gif) |
| 11 | [Check whether the data covers a question](ao-answerability-guardrail/README.md) | MCP coverage scores and the Python check | [GIF · 36 s](ao-answerability-guardrail.gif) |
| 12 | [Validate and reuse a departure metric](ao-validated-sql-attributes/README.md) | Web editor and MCP queries | [GIF · 50 s](ao-validated-sql-attributes.gif) |

## Open DuckDB directly

With [MiniPG and Unity Catalog running](../../README.md#start-minipg-and-unity-catalog), render the startup file. If you change the catalog or port, repeat this step.

```bash
varlock run --inject vars --filter UC_CATALOG,UC_PORT -- gomplate -f config/duckdb/init.sql.tmpl -o data/duckdb-init.sql
```

Open DuckDB 1.5.5 with Postgres (`pg`) and Iceberg (`uc`) attached. MiniPG supplies the database credentials at runtime. The startup file contains neither the password nor the Unity Catalog token. For a notebook or a script, use the demo's launch command instead.

```bash
UC_TOKEN="$(cat data/uc/etc/conf/token.txt)" \
	minipg run data/contextbase.pgdb -d app -- \
	duckdb -init data/duckdb-init.sql data/contextbase.duckdb
```

## Capture rules

1. Use Task only to install extensions, build images, start or stop services, and seed data. Run queries, API calls, and governance checks directly with the tools in each demo. Do not capture `task duckdb:sql` or `task pg:sql`.
2. Keep the `1680 × 1120` PNGs (`01.png`, `02.png`, and so on) and `frames.yaml` in a local working folder. Capture live browser screens in Chromium. For terminal frames, render verbatim output from a live run in headless Chromium. Keep private keys, provider keys, and bearer tokens out of images and docs.
3. Save the loop as `docs/assets/<feature-name>.gif`. Embed it in `docs/assets/<feature-name>/README.md` and the lab README. In the demo guide, explain what the sequence proves and which frames show browser or terminal output. Use the columns **Frame filename**, **Suggested hold**, **What it shows**, and **Caption (if needed)**. Keep captions out of the images.
4. List the tools and required key names. Document how to verify that no temporary containers, networks, or demo objects remain. [Stop the services](../../README.md#stop-and-reset) after your last demo.
