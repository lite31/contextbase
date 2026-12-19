# Contextbase

Contextbase is a working reference architecture for trustworthy agentic analytics across data platforms. You can inspect the rules an agent receives, read the SQL it generates, and check its answer against the underlying records without asking another model.

**Did Amsterdam Centraal meet its March 2025 departure target?** Two queries over the same timetable give opposite answers.

| What counts as a departure? | Count | Target | Difference | Verdict |
| --- | ---: | ---: | ---: | --- |
| Every scheduled departure | 21,712 | 21,000 | +712 | Exceeded |
| Scheduled departures after removing cancellations | 20,456 | 21,000 | −544 | Missed |

The lab uses the second definition. You'll build a five-station report, add incident labels from shift notes, and check the agent's answer against both. The records establish the shortfall. A note about wind and absent drivers cannot establish its cause.

## Get up and running

Run commands from the directory containing [Taskfile.yaml](Taskfile.yaml). Start with the offline tools below. The defaults work without an `.env.local` file.

| Path | First result | Requirements |
| --- | --- | --- |
| [Offline](#try-the-notes-offline) | `task demo` applies the policy to recorded scores for six notes. [Test the cutoff](#test-the-label-boundary) with `task check:boundary`. | Task, Varlock, Python. Add DuckDB for the boundary check. |
| [Local railway pipeline](#prerequisites) | `task check:evidence` checks the saved report against Iceberg and PostgreSQL after setup. | [Local tools](#prerequisites), a running Podman engine, and downloads. No provider key. |
| [Live AI](#auto-ontology-and-mcp) | `task ao:compare NOTES=1` combines two answers after compilation. | Seeded stores, Auto Ontology, and a model key. Live classification uses a separate key. |

To test metric portability separately, [run the Apache Ossie round-trip](#round-trip-a-metric-through-apache-ossie). It needs neither a seeded lab nor a model provider.

[Architecture](#architecture-and-storage) · [Dataset](#railway-data-and-business-rules) · [12 recorded demos](docs/assets/README.md) · [Varlock](#configure-the-lab-with-varlock) · [Troubleshooting](#troubleshooting) · [Shutdown](#stop-and-reset)

### Try the notes offline

Install [Task](https://taskfile.dev/installation/), the [standalone Varlock CLI](https://varlock.dev/getting-started/installation/), and Python 3.11 or later. The demo uses recorded scores, so you need no containers, data downloads, or provider account. The tested versions are Task 3.48 and Varlock 1.26.

From the lab directory, show only the labels the lab would publish:

```bash
task demo | awk -F, 'NR == 1 || $4 == "yes"'
```

```csv
note_id,label,probability,verdict
1,track_closure,0.96,yes
4,severe_weather,0.95,yes
4,staffing_shortage,0.93,yes
```

Why does note 5 have no label? Run `task demo` to see all 24 verdicts. Then filter with a lower cutoff:

```bash
task demo | awk -F, 'NR == 1 || $3 > 0.5'
```

Note 5 now appears with a weather score of `0.52`. The filter changes what you see. The [label policy](config/hand-labels.json) still marks the claim `unsettled` because the policy requires a score above `0.7` for `yes`. [Read the six cases](#read-the-station-notes) or continue to the railway lab.

### Test the label boundary

The three published scores all exceed 0.70. A query that ignores probability therefore looks correct. With [DuckDB 1.5.5](#install-duckdb-and-its-extensions) on `PATH`, add a fictional Amsterdam track closure in memory:

```bash
task check:boundary
```

| Closure score | Query without a cutoff | Query with `probability > 0.70` | Required result |
| ---: | --- | --- | --- |
| 0.69 | Included | Excluded | Excluded |
| 0.70 | Included | Excluded | Excluded |
| 0.71 | Included | Included | Included |

Look for `BOUNDARY_CHECKS_PASSED`. [The SQL](exec/check-boundary.sql) replays the two [recorded query patterns](docs/assets/ao-semantic-grounding/README.md) on a [five-row extract](config/march-summary.csv). It checks that Amsterdam keeps both original labels and 20,456 departures. The report must still contain five stations and 96,510 departures. This tests the SQL, not what a model will generate next time.

### Run the local pipeline

After installing the [prerequisites](#prerequisites), use this sequence in a **fresh lab only**. `task data:seed` recreates the Iceberg tables and replaces labels. For an existing lab, start the services and skip the seed. To see the intermediate results, follow [the batch replay](#replay-the-change-in-amsterdam) instead of running the seed.

```bash
# Terminal 1. Leave MiniPG running.
task doctor
task duckdb:install-ext
task pg:serve
```

```bash
# Terminal 2, in the same directory.
task uc:up
task data:seed
task check:evidence
```

Expect `ALL_EVIDENCE_CHECKS_PASSED` and three missed targets. [Compare the stations](#compare-the-stations) or [stop the lab](#stop-and-reset).

## Architecture and storage

The agent reads a saved summary. The verification query counts individual departures again. The two paths share source data, but a stale summary cannot verify itself.

```mermaid
flowchart TD
    Services[Iceberg departures] --> Refresh[DuckDB refresh]
    Targets[PostgreSQL targets] --> Refresh
    Refresh --> Summary[Saved station totals]
    Summary --> Agent[Auto Ontology]
    Rules[Glossary and instructions] --> Agent
    Notes[Shift notes] --> Classify[Recorded scores or live Jev]
    Classify --> Labels[PostgreSQL labels]
    Labels --> Agent
    Agent --> Report[Python combines answers]
    Services --> Count[Independent SQL count]
    Targets --> Count
    Count --> Check[Compare counts and status]
    Summary --> Check
    Check --> Review[Review the report]
    Report --> Review
```

`task check:evidence` compares the saved rows with the independent SQL result. **You** compare the agent's output with those rows. The check never calls the agent. `task ao:compare` rejects duplicate station-month rows and truncated results, but cannot detect a stale summary on its own.

### How the services connect

```mermaid
flowchart LR
    CLI[DuckDB CLI] -->|uc: Iceberg REST| UC[Unity Catalog OSS]
    UC -->|JDBC| Metadata[(MiniPG: unitycatalog)]
    CLI -->|read and write| Files[(Iceberg metadata and Parquet files)]
    CLI -->|pg| App[(MiniPG: app)]
    CLI --> Summary[(DuckDB summary)]
    Client[Web app, API or MCP] --> AO[Auto Ontology]
    AO --> App
    AO -->|read-only file| Summary
    AO --> State[(Separate pgvector catalog)]
```

| Component | Default address | Responsibility |
| --- | --- | --- |
| MiniPG | `127.0.0.1:54323` | Runs PostgreSQL for application tables and a separate Unity Catalog metadata database. |
| [Unity Catalog OSS 0.7.0](compose.yaml) | `127.0.0.1:8083` | Authorizes catalog requests and exposes table metadata through `/api/2.1/unity-catalog/iceberg`. |
| DuckDB 1.5.5 | Local CLI and database file | Attaches PostgreSQL as `pg` and Iceberg tables as `uc`. Reads and writes files under `data/store/`, mounted at the same path in the container. |
| [NVIDIA Auto Ontology](compose.ao.yaml), optional | Loopback ports `3200` (web), `3201` (API), `3203` (MCP) | Maintains a business glossary. Queries the DuckDB file through a read-only mount and PostgreSQL through the `readonly` role. |

Apache Iceberg is the **table format**. Unity Catalog manages the catalog and its permissions. Auto Ontology describes business terms and calculations. Revoking catalog access does not revoke access to a copy already saved in DuckDB. Protect the file and the PostgreSQL reader separately.

## Railway data and business rules

The [Dutch Railways dataset](https://blobs.duckdb.org/nl-railway/services-2025-03.csv.gz) supplies the March 2025 observations (CC BY 4.0). [The seed](exec/01-pg-seed.sql) adds **fictional targets and shift notes**. They are exercises, not claims about the operator's performance standards or actual incidents.

| Input | What one row represents | Use in the lab |
| --- | --- | --- |
| `services-2025-03.csv.gz` (29 MB) | One stop on a service, including stops with no departure | Keep 1,678,417 scheduled departures from 1,902,543 stops. A service can depart from several stations. |
| [stations.parquet](https://blobs.duckdb.org/stations.parquet) (29 KB) | One station | Look up names and station types across 578 rows. |
| [tariffs.parquet](https://blobs.duckdb.org/tariffs.parquet) (204 KB) | A tariff for a station pair | Test restricted access to 158,802 rows. Fares do not enter the report. |
| `station_targets` | One station and month | Compare each of five counts with its target. |
| `station_notes` | One dated report from a member of station staff | Test six cases, including a cancelled plan and a reference to another station. |
| `note_labels` | One affirmative label for a note | Keep several labels per note without multiplying departures. |

```mermaid
erDiagram
    STATIONS |o--o{ SERVICES : station_code
    STATIONS ||--o{ STATION_TARGETS : station_code
    STATIONS ||--o{ STATION_NOTES : station_code
    STATION_NOTES ||--o{ NOTE_LABELS : note_id
    STATION_TARGETS ||--|| STATION_SLA_SUMMARY : station_and_month
```

These are logical joins across stores. The station lookup has no match for 2,611 scheduled departure rows, so an inner join to `stations` would undercount the network. All five targeted stations have a match.

Match `station_code` and the month of `service_date` to a target. Count a stop only if it has a departure time. Exclude it if either the stop or the whole service was cancelled. The rule includes replacement transport: Amsterdam's 20,456 departures comprise 19,033 trains, 1,321 replacement metros, and 102 buses.

Group labels **before** joining them to the summary. Otherwise Amsterdam's two labels turn one station row into two. Grouping by station alone works here because every note belongs to March. For more months, include the month of `noted_on` in the join.

## Prerequisites

Start with the [offline tools](#try-the-notes-offline). For the full pipeline, add these tools to `PATH`:

- [MiniPG](https://github.com/progrium/minipg/releases), [gomplate](https://docs.gomplate.ca/installing/), and `curl`.
- [Podman](https://podman.io/) with a running engine and `podman compose`.
- DuckDB `1.5.5` and the extensions in [Install DuckDB and its extensions](#install-duckdb-and-its-extensions).
- `openssl` for the optional [Unity Catalog reader check](#verify-the-unity-catalog-reader).

## Run the lab

If you already ran the [local pipeline](#run-the-local-pipeline), skip to [the independent query](#query-across-minipg-unity-catalog-and-duckdb). Otherwise, follow these steps to inspect each stage. No provider key is required.

### Install DuckDB and its extensions

If `duckdb --version` already reports `v1.5.5`, skip this installation block. Otherwise, install the pinned CLI and put it first on `PATH`:

```bash
task duckdb:install-cli
export PATH="$HOME/.duckdb/cli/$(varlock printenv DUCKDB_VERSION):$PATH"
```

Run `task doctor` before you start any services. Confirm that it prints `Ready to start MiniPG with task pg:serve.`, and then install the `iceberg`, `postgres`, and community `jev` extensions:

```bash
task doctor
task duckdb:install-ext
```

### Start MiniPG and Unity Catalog

In **terminal 1**, start MiniPG and leave it running:

```bash
task pg:serve
```

In **terminal 2**, open the lab directory and check that `duckdb --version` still reports `v1.5.5`. If it reports another version, repeat the `export PATH` command. Start Unity Catalog Open Source Software (OSS) and check the connections:

```bash
task uc:up
task uc:status
task duckdb:sql SQL="SHOW DATABASES"
```

Look for `contextbase` in the catalog list. DuckDB lists `contextbase`, `pg`, and `uc`. An anonymous catalog request to `127.0.0.1:8083` returns HTTP `401`. [Inspect the three stores](docs/assets/foundation/README.md) to check each response.

<details>
<summary>Watch the connection checks (38 s)</summary>

![Unity Catalog rejects an anonymous request and lists the catalog for an authenticated client. DuckDB shows all three databases.](docs/assets/foundation.gif)

</details>

`task uc:up` creates the `unitycatalog` database in MiniPG and writes `server.properties` and `hibernate.properties` under `data/uc/etc/conf/` with mode `0600`. It starts `contextbase-uc` with `server.authorization=enable`, waits for the anonymous `401` response, and runs `exec/uc.sh setup contextbase default`.

### Seed the railway data

If you already seeded the lab, run only `task check:evidence`. You can [inspect the snapshots](docs/assets/duckdb-iceberg/README.md#inspect-the-snapshots) without resetting the data.

For a fresh lab, choose **one** of the two paths below. Both download about 30 MB on the first run, recreate all three Iceberg tables, and replace the note labels.

#### Load the final results in one step

```bash
task data:seed
task check:evidence
```

Look for `ALL_EVIDENCE_CHECKS_PASSED`. Then [check the station totals](#query-across-minipg-unity-catalog-and-duckdb).

#### Replay the change in Amsterdam

Instead of `task data:seed`, load both batches and check Amsterdam before removing cancellations:

```bash
task data:download
task data:seed-pg
task data:seed-uc
task data:batch1
task data:batch2
task duckdb:sql SQL="SELECT actual_departures, target_departures, delta, sla_status FROM contextbase.main.station_sla_summary WHERE station_code = 'ASD'"
```

Expect `21712`, `21000`, `712`, and `exceeded`. Now remove the cancelled departures and run the same query:

```bash
task data:delete-cancelled
task duckdb:sql SQL="SELECT actual_departures, target_departures, delta, sla_status FROM contextbase.main.station_sla_summary WHERE station_code = 'ASD'"
task check:evidence
```

Amsterdam now has 20,456 departures, a difference of `-544`, and a status of `missed`. [Query the Iceberg snapshots](docs/assets/duckdb-iceberg/README.md#inspect-the-snapshots) to revisit either count.

| Stage | Change in Iceberg | All departures | Amsterdam |
| --- | ---: | ---: | ---: |
| March 1 to 15 | +820,495 | 820,495 | 11,058 |
| March 16 to 31 | +857,922 | 1,678,417 | 21,712 |
| Delete cancellations | −77,079 | 1,601,338 | 20,456 |

Each batch and the deletion trigger a [summary rebuild](exec/07-duckdb-rollup.sql). Until the deletion, `actual_departures` counts every scheduled departure. `valid_departures` already excludes cancellations. After the deletion, both columns agree.

![Amsterdam falls below target after cancellations. DuckDB compares the current summary with the live Iceberg counts.](docs/assets/duckdb-iceberg.gif)

### Query across MiniPG, Unity Catalog, and DuckDB

Check the five rows in `sla_variance` against the [station totals](#compare-the-stations). Both seed paths end with this summary from `task check:evidence`:

```text
check_status                keyword_hits  confirmed_closures  multi_label_notes  untestable_claims  missed_stations
ALL_EVIDENCE_CHECKS_PASSED  3             1                   1                  1                  3
```

Inspect the local summary or open an interactive shell with `pg` and `uc` attached:

```bash
task duckdb:sql SQL="SELECT * FROM contextbase.main.station_sla_summary"
task duckdb:shell
```

In the shell, count the remaining Iceberg rows for each PostgreSQL target. This query never reads `station_sla_summary`:

```sql
SELECT t.station_code, t.target_month, count(*) AS departures,
       t.target_departures, count(*) - t.target_departures AS delta
FROM uc.default.services AS s
JOIN pg.station_targets AS t
  ON s.station_code = t.station_code
 AND date_trunc('month', s.service_date)::DATE = t.target_month
WHERE t.target_month = DATE '2025-03-01'
GROUP BY t.station_code, t.target_month, t.target_departures
ORDER BY t.station_code;
```

Exit with `.exit` before another process opens the file. [The full check](exec/check-evidence.sql) also verifies that no cancellations remain and compares all five rows with the saved report.

### Compare the stations

The five targeted stations account for 96,510 of the 1,601,338 departures. Attainment is the count divided by the target, expressed as a percentage.

| Station | Departures | March target | Difference | Status | Attainment |
| --- | ---: | ---: | ---: | --- | ---: |
| Amsterdam Centraal (`ASD`) | 20,456 | 21,000 | −544 | Missed | 97.41% |
| Eindhoven Centraal (`EHV`) | 10,704 | 10,500 | +204 | Exceeded | 101.94% |
| Rotterdam Centraal (`RTD`) | 15,741 | 17,000 | −1,259 | Missed | 92.59% |
| Schiphol Airport (`SHL`) | 20,539 | 20,000 | +539 | Exceeded | 102.70% |
| Utrecht Centraal (`UT`) | 29,070 | 31,000 | −1,930 | Missed | 93.77% |

### Read the station notes

The [policy and recorded scores](config/hand-labels.json) use `jev-1.14.0` and four labels per note. Above 0.70 means `yes`. Below 0.30 means `no`. Both endpoints and all scores between them are `unsettled`. The [loader](exec/02-pg-load-note-labels.sql) saves only `yes` rows, so a missing label does not tell you which other verdict it received.

| Note | What the staff member reported | Published labels |
| --- | --- | --- |
| 1 · UT | A switch failure closed four tracks. | `track_closure` (0.96) |
| 2 · SHL | Staff cancelled both the planned closure and the walkout. | None |
| 3 · EHV | Utrecht closed tracks. Eindhoven stayed open. | None |
| 4 · ASD | High winds and a shortage of drivers affected the shift. | `severe_weather` (0.95), `staffing_shortage` (0.93) |
| 5 · RTD | Staff mentioned sleet without declaring a disruption. | None. The weather score was 0.52. |
| 6 · RTD | The dispatcher attributed quieter platforms to remote work. | None. The evidence check marks the claim `not_directly_testable`. |

In the [DuckDB notebook](docs/assets/duckdb-ui-offline-evidence/README.md), check why only one of three keyword matches confirms a closure at the reporting station.

<details>
<summary>Watch the note and station checks (44 s)</summary>

![DuckDB compares six notes with confirmed closures, then checks the five station totals against Iceberg and PostgreSQL.](docs/assets/duckdb-ui-offline-evidence.gif)

</details>

You can [stop the lab](#stop-and-reset) here or use the seeded stores for the following experiments.

## Optional experiments

| Try this | Provider key |
| --- | --- |
| [Test a label at the cutoff](#test-the-label-boundary) or [round-trip a metric](#round-trip-a-metric-through-apache-ossie) | None. Both use fixtures instead of live stores. |
| [Revoke access on an open connection](#verify-the-unity-catalog-reader) | None |
| [Compare live predictions with the recorded scores](#classify-notes-live-with-typesafe-system-one) | `TYPESAFE_API_KEY` |
| [Test both database connections](#build-auto-ontology) | None |
| [Start Auto Ontology](#start-auto-ontology-and-mcp), [compile terms](#compile-the-four-tables), or [connect an MCP client](#connect-an-mcp-client) | `DEFAULT_MODELS_API_KEY` for the server |
| [Add a glossary](#check-how-the-glossary-changes-an-answer), [compare answers](#compare-answers-from-both-databases), [check coverage](#ask-a-question-the-data-cannot-answer), or [validate a metric](#validate-a-departure-metric) | Uses the running Auto Ontology server |

Live provider calls can incur charges. The GIFs show recorded runs. You can watch them without supplying a key.

### Verify the Unity Catalog reader

Start from a seeded lab with MiniPG and Unity Catalog running. **Warning:** `task uc:check-reader` modifies the reader's grants and reapplies the lab defaults on exit. If you need to keep custom grants, run this check in a separate lab:

```bash
task uc:check-reader
```

The reader counts 1,601,338 departures. After the check revokes `SELECT`, the same connection receives HTTP `403`. Look for `ALL_UC_READER_CHECKS_PASSED` and no leftover disposable containers or networks. The [reader walkthrough](docs/assets/unity-catalog-oidc/README.md) covers OpenID Connect (OIDC), SQL restrictions, pinned snapshots, and the `0600` audit log.

<details>
<summary>Watch access change on an open connection (50 s)</summary>

![The reader can query services until Unity Catalog revokes SELECT. Both queries on the open connection then return HTTP 403.](docs/assets/unity-catalog-oidc.gif)

</details>

### Classify notes live with TypeSafe System One

[Configure `TYPESAFE_API_KEY`](#add-a-provider-only-when-you-need-it). Send the six notes to TypeSafe and inspect the predictions:

```bash
task data:classify-notes && cat data/note-labels.csv
```

`task data:classify-notes` archives request and response JSON files under `data/jev-requests/` and checks settled verdicts against [`config/hand-labels.json`](config/hand-labels.json). **If the check fails, stop here.** The previous CSV stays in place.

After a successful check, run these commands only if you want to **replace `pg.note_labels`** with the live affirmative results:

```bash
task data:load-note-labels
task check:evidence
```

In the [Jev demo](docs/assets/jev-classification/README.md), three notes mention a closure. Only note 1 confirms one at the station that filed the note.

<details>
<summary>Watch Jev distinguish a closure from a cancelled plan (48 s)</summary>

![Python compares live predictions with recorded labels. DuckDB shows how the station name changes the closure question.](docs/assets/jev-classification.gif)

</details>

## Auto Ontology and MCP

The ontology runs as a separate service. You can revise a definition and repeat a question without rebuilding the Iceberg tables. Start with the [seeded stores](#seed-the-railway-data) for live queries. For the standalone Ossie check, you need only the checkout from the next step and the [round-trip prerequisites](#round-trip-a-metric-through-apache-ossie).

| Step | Auto Ontology does this | You decide or verify this |
| --- | --- | --- |
| Compile | Reads connected schemas and samples, then proposes terms and relationships. | Check the four table bindings and the generated names. |
| Define | Makes glossary entries and instructions available to the agent. | Define a targeted station, require `probability > 0.7`, and specify how to group labels. |
| Query | Generates SQL and selects a connector for each statement. | Inspect the SQL and compare each count with the independent query. |
| Evaluate | Reports whether the catalog covers a question. | Decide whether the records support the conclusion. Coverage cannot prove causation. |

### Build Auto Ontology

Use [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) at commit `5d5a7cb0`. If you already have that checkout, set `AO_CHECKOUT` in `.env.local` to its absolute path. Otherwise, create a fresh checkout at the default path:

```bash
git clone https://github.com/NVIDIA/auto-ontology.git "$HOME/third-party/auto-ontology" &&
	git -C "$HOME/third-party/auto-ontology" checkout --detach 5d5a7cb0
```

For Ossie only, [skip the image build](#round-trip-a-metric-through-apache-ossie). For the live service, close any interactive DuckDB session. Build the images and check read-only access to both data sources without a model key:

```bash
task test
task ao:build
task ao:diagnostics
```

[`exec/ao-read-check.py`](exec/ao-read-check.py) prints `duckdb 5` and `postgres 5`. The [read-only demo](docs/assets/readonly-boundaries/README.md) also checks that PostgreSQL denies a delete inside a transaction.

<details>
<summary>Watch the read-only checks (20 s)</summary>

![PostgreSQL denies a delete by the readonly role. The diagnostic container counts five rows in each database.](docs/assets/readonly-boundaries.gif)

</details>

### Start Auto Ontology and MCP

After [both connectors pass](#build-auto-ontology), [configure `DEFAULT_MODELS_API_KEY`](#add-a-provider-only-when-you-need-it). If you have an existing database, [check the volume credentials](#reuse-an-auto-ontology-volume) before starting the stack:

```bash
task ao:up
```

Open the [web app](http://127.0.0.1:3200) and sign in with `AO_ADMIN_EMAIL` (`admin@example.com` by default). Run `varlock reveal AO_ADMIN_PASSWORD` in a private terminal to get the password. The API listens on `127.0.0.1:3201`, and the Model Context Protocol (MCP) server listens on `127.0.0.1:3203`.

#### Compile the four tables

1. In **Data**, find `station_targets`, `station_notes`, and `note_labels` under `app`. Check that `contextbase` contains `station_sla_summary`.
2. Compilation sends schema information and sample data to the configured provider. If the tables are not compiled yet, open **Settings → Management** and enable semantic compilation.
3. In **Business Glossary**, [check the four table bindings](docs/assets/ao-ontology-compilation/README.md). Note the generated term for `note_labels`. The name can vary between runs.

![Auto Ontology generates one term per table. The graph connects station notes to labels, and the glossary shows the DuckDB columns.](docs/assets/ao-ontology-compilation.gif)

#### Connect an MCP client

If you prefer the web API, [skip to the glossary](#check-how-the-glossary-changes-an-answer). Otherwise, install [mcpc](https://github.com/apify/mcpc) and sign in through the browser. If `@contextbase` is already connected, skip the first two commands.

```bash
mcpc login http://127.0.0.1:3203/mcp
mcpc connect http://127.0.0.1:3203/mcp @contextbase
mcpc @contextbase tools-list
mcpc --json @contextbase tools-call check_readiness
mcpc --json @contextbase tools-call search_terms query:=station
```

Look for nine tools and the station terms. The [discovery demo](docs/assets/ao-agent-discovery-mcp/README.md) shows `can_execute_sql: false` even though term search works. If you see that result, check the reported blockers and the connections in **Data** before asking for SQL.

<details>
<summary>Watch MCP discovery and readiness checks (46 s)</summary>

![The MCP client discovers nine tools and three station terms while the readiness check reports that SQL cannot run.](docs/assets/ao-agent-discovery-mcp.gif)

</details>

#### Check how the glossary changes an answer

Before applying settings, ask "What probability makes a note label affirmative?" in the web app and save the answer. For the exact station question in the GIF, use the [before-and-after walkthrough](docs/assets/ao-semantic-grounding/README.md). If you already applied the glossary, use the recorded baseline instead of removing your settings.

[`scripts/semantic_input.py`](scripts/semantic_input.py) requires an exact term name. If the term bound to `note_labels` differs from `Note Label`, update `terms[0].name` in your lab copy of [`config/semantic-input.json`](config/semantic-input.json) before running:

```bash
task ao:semantic-input
```

Repeat the question in a new conversation. Look for `probability > 0.7`. In the recording, the five station totals stay the same, but only the second query checks the cutoff. Rerun `task ao:semantic-input` to confirm that the prompt and glossary entries already exist.

The recording supplies three labels as inline SQL values so one DuckDB statement can use them. Run [the boundary check](#test-the-label-boundary) to see why those three rows alone cannot distinguish the two queries. The next experiment uses two live connections instead.

![The model adds a strict probability cutoff and groups labels by station before joining them to departures.](docs/assets/ao-semantic-grounding.gif)

#### Compare answers from both databases

```bash
task ao:compare NOTES=1
```

[`scripts/compare.py`](scripts/compare.py) asks for the DuckDB summary and PostgreSQL labels separately. Python groups the labels and joins the answers by station code. [`scripts/ao_client.py`](scripts/ao_client.py) uses an active `mcpc` session when one exists and falls back to the web API otherwise. Check the [combined results](docs/assets/ao-multi-db-routing/README.md) against the [station totals](#compare-the-stations). With the offline seed, Amsterdam appears once with both labels:

```text
ASD 2025-03 20456 21000 -544 missed severe_weather,staffing_shortage
```

<details>
<summary>Watch the two queries produce one report (36 s)</summary>

![DuckDB returns station totals, PostgreSQL returns note labels, and Python combines them into five station rows.](docs/assets/ao-multi-db-routing.gif)

</details>

#### Ask a question the data cannot answer

```bash
task ao:check-unanswerable
```

[`scripts/check_unanswerable.py`](scripts/check_unanswerable.py) asks which passengers bought the most first-class snacks. Expect `coverage: 0`. This command checks the coverage score only. It does not test whether a model refuses to speculate. The [coverage demo](docs/assets/ao-answerability-guardrail/README.md) shows why a positive score cannot establish what caused Rotterdam to miss its target.

<details>
<summary>Watch the catalog coverage check (36 s)</summary>

![The catalog matches station targets but finds no matching fields for passenger snack purchases.](docs/assets/ao-answerability-guardrail.gif)

</details>

#### Validate a departure metric

In **Business Glossary**, open the term for `station_sla_summary`. If `departure_attainment_pct` already exists, inspect it. Otherwise, choose **Create New SQL Attribute**, name it `departure_attainment_pct`, and validate this single-expression query:

```sql
SELECT ROUND(100.0 * actual_departures / target_departures, 2) AS departure_attainment_pct
FROM main.station_sla_summary
```

Once the editor reports `SQL is valid.`, save the attribute. Ask "What was the departure attainment percentage for each targeted station in March 2025?" Check Amsterdam against `97.41%`. The [metric walkthrough](docs/assets/ao-validated-sql-attributes/README.md) shows how to test an invalid column, retrieve the formula over MCP, and remove only the attribute you created.

<details>
<summary>Watch the original two-column SQL validation (50 s)</summary>

The recording uses a valid reporting query. Compare it with the single-expression attribute above before [exporting to Ossie](#round-trip-a-metric-through-apache-ossie).

```sql
SELECT station_code, ROUND(100.0 * actual_departures / target_departures, 2) AS departure_attainment_pct
FROM main.station_sla_summary
```

![The editor rejects an unknown column and accepts the corrected formula. MCP returns departure percentages for five stations.](docs/assets/ao-validated-sql-attributes.gif)

</details>

## Round-trip a metric through Apache Ossie

[Apache Ossie](https://ossie.apache.org/) is a vendor-neutral format for sharing semantic definitions. An export carries the calculation, not the station records. A query can pass SQL validation and still export the wrong field.

Use Task, Varlock, Git, `tar`, [uv](https://docs.astral.sh/uv/getting-started/installation/), a running Podman engine, and the [pinned Auto Ontology checkout](#build-auto-ontology). Allow downloads for Python 3.12, the locked dependencies, `pgvector/pgvector:pg17`, and the [DuckDB community extension](https://duckdb.org/community_extensions/extensions/ossie). No server startup, railway seed, or provider key is required.

```bash
task check:ossie
```

1. The task extracts commit `5d5a7cb0` into a temporary directory. It uses the server's lockfile without modifying your checkout.
2. [The check](scripts/check_ossie.py) imports the [March model](config/ao/march-model.yaml) into an empty Auto Ontology catalog and exports Ossie YAML. It imports that YAML into a second empty catalog and exports it again. Embedding is disabled.
3. DuckDB runs both exports against [the five station rows](config/march-summary.csv). The check compares the calculated field and two aggregate metrics with direct SQL. It repeats the round-trip for each definition below, using a fresh temporary PostgreSQL container for each catalog.

| Definition | Amsterdam field before import | After import | Separate aggregate metric |
| --- | --- | --- | ---: |
| `SELECT station_code, ROUND(...)` | `ASD` | `ASD` | 97.41% |
| `SELECT ROUND(...)` | 97.41% | 97.41% | 97.41% |

Expect `OSSIE_ROUND_TRIP_PASSED` only if the check reproduces **both** results. The [pinned NVIDIA converter](https://github.com/apache/ossie-converters/tree/ba8c7b8eb9be74f46a75c0389f2057f463e7eeb6/nvidia) takes the first expression in the original recording's `SELECT` list. For a report, selecting `station_code` first is useful. For an exported attribute, select only its formula. Across all stations the aggregate must be 96,510 departures and 96.99% of the combined target.

**Compatibility limit:** Auto Ontology exports `0.3.0.dev0`. For DuckDB 1.5.5 with `ossie` build `5180c67`, the adapter wraps the model in a `semantic_model` array, declares `0.2.0.dev0`, renames `nonportable_dialects` to `dialects`, and drops vendor metadata. It leaves SQL expressions intact. The task prints the installed extension version because community builds can change. This single-table check says nothing about relationships, grants, full glossary fidelity, or agent answers.

The task removes its temporary catalogs, environment, and extension directory. The container image and uv download cache can remain. It never uses the running lab's databases.

## Verification checklist

| Question | Run | Look for |
| --- | --- | --- |
| Which claims qualify? | `task demo` | 3 `yes`, 20 `no`, 1 `unsettled` |
| Does exactly 0.70 count? | `task check:boundary` | `BOUNDARY_CHECKS_PASSED`, with `grounded` false at 0.70 |
| Does the report agree with the records? | `task check:evidence` after seeding | `ALL_EVIDENCE_CHECKS_PASSED` |
| Did the formula survive interchange? | `task check:ossie` | `OSSIE_ROUND_TRIP_PASSED` |
| Does the live answer match? | `task ao:compare NOTES=1` after compilation | Compare all five rows and labels with [the reference](#compare-the-stations). |

The [12 recorded demos](docs/assets/README.md) include commands, expected results, and frame-by-frame explanations. You can watch them without calling a provider.

## Troubleshooting

| Symptom | Next step |
| --- | --- |
| `task doctor` fails | Check the named tool, `podman info`, `podman compose version`, and `duckdb --version` in the terminal running Task. |
| DuckDB cannot attach `uc` | Check `task pg:status`, `task uc:status`, and `task uc:logs`. Start MiniPG before `task uc:up`. A `401` for an anonymous request is expected. |
| The saved summary is stale | Check the batch counts first. If the source is correct, run `task data:refresh-rollup` and repeat `task check:evidence`. Do not reseed to fix a stale copy. |
| DuckDB reports a file lock | Exit the interactive shell with `.exit` and close any notebook using the file before another writer opens it. |
| The glossary update cannot find `Note Label` | Check the term bound to `note_labels` and [match the exact name](#check-how-the-glossary-changes-an-answer). |
| Auto Ontology cannot sign in after a move | [Recover the original credentials](#reuse-an-auto-ontology-volume). Keep the volume. |

## Stop and reset

Stop only the services you started. If you did not run Auto Ontology, skip `task ao:down`. These commands keep `data/` and the Auto Ontology volume:

```bash
task ao:down
task uc:down
task pg:stop
```

To delete Auto Ontology's `pgvector` volume, run:

```bash
task ao:destroy
```

To wipe Unity Catalog metadata and Iceberg files (`data/uc/`, `data/store/`, and the `unitycatalog` database in MiniPG), run:

```bash
task uc:destroy
```

To remove all local lab data and downloads, stop the services and remove `data/`. Removing `data/` does **not** remove the separate Auto Ontology volume. Run `task ao:destroy` only if you also want to delete that volume.

## Configure the lab with Varlock

Task runs commands through Varlock. The lab's `.env.schema` defines the defaults and validation rules. You do not need to copy a file or source shell exports.

To try a different port once, run `UC_PORT=18083 task config`. To keep that port across commands, put `UC_PORT=18083` in `.env.local`. Git ignores `.env.local`. Shell values take precedence over local settings.

Put configuration **before** `task` so Varlock can validate it. Put task arguments such as `SQL`, `FILE`, `NOTES`, `QUESTION`, and `MCP_SESSION` **after** the task name. When you change a service port, restart that service and use the same setting for its clients.

Keep `UC_SCHEMA=default`. The seed scripts recreate tables in `uc.default`. Varlock rejects other schema names so a seed cannot silently replace tables in the wrong schema.

Varlock generates and caches the local PostgreSQL reader password, the Auto Ontology database and admin passwords, and the Auto Ontology auth secret. Keep the Varlock cache while you use those databases. Clearing the cache or moving the checkout can change the generated credentials. Use `task pg:readonly` to sync the reader password on a running MiniPG instance.

`task check:ossie` uses a separate password that Varlock generates for that run. You do not need to set or save it.

### Add a provider only when you need it

Add only the line you need to `.env.local`. Then run `varlock load` in a terminal. Varlock prompts for the secret and replaces `varlock(prompt)` with an encrypted value. Never put a real key in `.env.schema` or in a Task argument.

```dotenv
# task data:classify-notes
TYPESAFE_API_KEY=varlock(prompt)
# task ao:up
DEFAULT_MODELS_API_KEY=varlock(prompt)
```

### Reuse an Auto Ontology volume

Keep the same `AO_ADMIN_EMAIL` and credentials. If you no longer have the Varlock cache, set `AO_DB_PASSWORD`, `AO_ADMIN_PASSWORD`, and `AO_AUTH_SECRET` to `varlock(prompt)` in `.env.local`. Run `varlock load` and enter the original values before starting Auto Ontology. **Warning:** Do not run `task ao:destroy` to fix a login error, because `task ao:destroy` deletes the volume.

## Developer reference

Run `task --list` to discover commands and `task config` to validate settings with secrets masked. With `openssl` on `PATH`, `task test` runs the offline Python suites. The two standalone checks use the same March extract. To reproduce it after seeding, run:

```bash
task duckdb:sql SQL="SELECT station_code, target_month, actual_departures, target_departures FROM contextbase.main.station_sla_summary ORDER BY station_code"
```

[`Taskfile.yaml`](Taskfile.yaml) includes the [`pg`](Task.pg.yaml), [`uc`](Task.uc.yaml), [`duckdb`](Task.duckdb.yaml), [`data`](Task.data.yaml), and [`ao`](Task.ao.yaml) commands. For a new setting, update `.env.schema` and the Varlock filter for the command that consumes it. Run `varlock load --agent` and `task test` before trying the command.

### Where the pipeline stores data

| Location on disk | Stored content | Access path |
| --- | --- | --- |
| `data/nl-railway/` | Downloaded March 2025 Dutch Railways source files (`stations.parquet`, `tariffs.parquet`, `services-2025-03.csv.gz`). | Loaded by [`Task.data.yaml`](Task.data.yaml) |
| `data/contextbase.pgdb`, database `app` | Mutable OLTP tables (`station_targets`, `station_notes`, `note_labels`) with `SELECT` granted to the `readonly` role. | `pg.*` in DuckDB, `task pg:sql`, or Auto Ontology |
| `data/contextbase.pgdb`, database `unitycatalog` | Unity Catalog metadata only. Stores catalog, schema, table names, column schemas, and current Iceberg snapshot pointers. | Managed by Unity Catalog on `127.0.0.1:8083` |
| `data/store/` | Iceberg Parquet files, manifests, and snapshots for `uc.default.stations`, `uc.default.services`, and `uc.default.tariffs`. | `uc.*` in DuckDB through Iceberg REST |
| `data/contextbase.duckdb` | Local materialized rollup table (`contextbase.main.station_sla_summary`). | Default `contextbase` catalog in DuckDB, or read-only in Auto Ontology |

### Which scripts write to each store

The seed runs scripts `01` through `04` once, and then runs `05` for each batch and `06` for the deletion. Script `07` refreshes the summary after each batch and after the deletion.

| Script | Store | Role |
| --- | --- | --- |
| [`exec/01-pg-seed.sql`](exec/01-pg-seed.sql) | MiniPG (`app`) | Upserts 5 station departure targets, 6 canonical shift notes, and the `note_labels` schema. |
| [`exec/02-pg-load-note-labels.sql`](exec/02-pg-load-note-labels.sql) | MiniPG (`app`) | Replaces `pg.note_labels` in one transaction with affirmative (`verdict = 'yes'`) rows from standard input. |
| [`exec/03-uc-schema.sql`](exec/03-uc-schema.sql) | Unity Catalog (`uc.default`) | Drops and recreates managed Iceberg tables `stations`, `services`, and `tariffs`. |
| [`exec/04-uc-load-static.sql`](exec/04-uc-load-static.sql) | Unity Catalog (`uc.default`) | Loads `stations.parquet` (578 rows) and restricted `tariffs.parquet` (158,802 rows). |
| [`exec/05-uc-load-batch.sql`](exec/05-uc-load-batch.sql) | Unity Catalog (`uc.default`) | Filters scheduled departures, normalizes delays and cancellations, and appends Batch 1 or Batch 2 from `services-2025-03.csv.gz`. |
| [`exec/06-uc-delete-cancelled.sql`](exec/06-uc-delete-cancelled.sql) | Unity Catalog (`uc.default`) | Deletes 77,079 cancelled departures in Iceberg and moves Amsterdam Centraal below target. |
| [`exec/07-duckdb-rollup.sql`](exec/07-duckdb-rollup.sql) | DuckDB (`contextbase.main`) | Rebuilds `station_sla_summary` from `uc.default.services`, `uc.default.stations`, and `pg.station_targets`, and then runs `CHECKPOINT`. |
| [`exec/check-evidence.sql`](exec/check-evidence.sql) | All three stores | Runs 12 offline fail-closed assertions over row counts, false-positive filtering, multi-label preservation, grain-safe variance, and rollup parity. |
| [`exec/pg-readonly.sql`](exec/pg-readonly.sql) | MiniPG (`app`) | Creates or updates the `readonly` PostgreSQL role used by [`scripts/classify_notes.py`](scripts/classify_notes.py) and Auto Ontology. |
| [`exec/uc.sh`](exec/uc.sh) | Unity Catalog container | Handles container startup (`umask 077`), HTTP `401` health checks, CLI calls, and idempotent catalog and schema creation. |
| [`exec/ao-read-check.py`](exec/ao-read-check.py) | Auto Ontology container | Verifies read-only connectivity to `data/contextbase.duckdb` (`station_sla_summary`) and MiniPG `readonly` (`station_targets`) when `task ao:diagnostics` runs. |
| [`exec/uc/Containerfile.uc-reader`](exec/uc/Containerfile.uc-reader) | Isolated reader image | Builds `localhost/contextbase-uc-reader:1.5.5` with Python `3.13`, DuckDB `1.5.5` (`httpfs`, `avro`, `iceberg`), and `sqlglot` `26.12.1`. |
| [`exec/uc/uc_runner.py`](exec/uc/uc_runner.py) | Host orchestrator | Provisions least-privilege OIDC grants, runs a disposable local OIDC issuer, launches the hardened reader container, drives `REVOKE SELECT`, and cleans up when `task uc:check-reader` runs. |
| [`exec/uc/uc_reader.py`](exec/uc/uc_reader.py) | Isolated reader library | Enforces RFC 8693 token exchange, a closed `sqlglot` abstract syntax tree (AST) allowlist, live Iceberg REST authorization, snapshot pinning (`AT (VERSION => ...)`), and fail-closed `0600` JSON Lines (JSONL) audit logging. |
| [`exec/uc/uc_check.py`](exec/uc/uc_check.py) | Isolated reader CLI | Serves local OIDC discovery and JSON Web Key Set (JWKS) endpoints, and then runs the verification stages and audit-log checks inside the reader container. |

## Design choices

<details>
<summary>What changed from earlier labs</summary>

Contextbase builds on Lakebase and replaces the former Answertrail lab. Four changes simplify the setup:

- Managed Apache Iceberg tables in `data/store/` through Unity Catalog OSS (`uc.default.*`) replace the AWS S3 Emulator and custom CA bundle plumbing.
- One Postgres-backed Unity Catalog OSS instance (`unitycatalog` database in MiniPG) replaces the separate H2-backed Unity Catalog and Python `deltalake` export step.
- The Postgres schema omits three unused lookup tables (`vendors`, `rate_codes`, and `payment_types`).
- Six canonical shift notes replace 24 synthetic notes, with one note per classification edge case.

</details>

### Why the lab pins DuckDB

NVIDIA Auto Ontology pins DuckDB `1.5.5` in `uv.lock`. DuckDB `2.0` writes storage format `999`, and a `1.5.5` reader rejects that format. [`Task.duckdb.yaml`](Task.duckdb.yaml) checks the CLI version before running SQL so the Auto Ontology container can open `data/contextbase.duckdb` read-only.

Two extension findings on DuckDB `1.5.5` (`osx_arm64`) shaped the rollup and classification layout:

- `openivm` returns HTTP `404` on DuckDB `1.5.5` (`osx_arm64`). Live testing also showed that OpenIVM materialized views on `uc.default.*` return `true` from `PRAGMA refresh` while silently missing new Iceberg inserts. [`exec/07-duckdb-rollup.sql`](exec/07-duckdb-rollup.sql) rebuilds a plain local table (`contextbase.main.station_sla_summary`) and runs `CHECKPOINT` so read-only readers see updates immediately.
- `querio_jev` returns HTTP `404` on DuckDB `1.5.5` (`osx_arm64`). The `jev` community extension installs cleanly (`task duckdb:install-ext`) for in-SQL TypeSafe System One predicates. Standalone offline and archived live classification stays in [`scripts/classify_notes.py`](scripts/classify_notes.py).

### How Auto Ontology routes requests

Auto Ontology `5d5a7cb0` [routes SQL to the right database](docs/assets/ao-multi-db-routing/README.md) with `resolve_connector_for_sql`. The images need no patches. The app services share `db`'s loopback network (`network_mode: service:db`) so internal UserInfo requests and host OAuth discovery use the same origin. Ports `3200`, `3201`, and `3203` avoid the upstream defaults (`3000`, `3001`, and `3003`) and the former Answertrail ports (`3100`, `3101`, and `3103`).

The Caddy proxy in [`config/ao/Caddyfile`](config/ao/Caddyfile) sits in front of `frontend` and `mcp`. It changes the advertised authorization server from `http://127.0.0.1:3200/` to Better Auth's issuer, `http://127.0.0.1:3200/api/auth`, so the URLs match under RFC 8414 Section 3.3.
