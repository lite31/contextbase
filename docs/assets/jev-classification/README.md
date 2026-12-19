# Compare keyword matches with Jev predictions

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

A keyword search finds three possible closures. Only one happened at the station that filed the note. Compare the [six recorded notes](../../../README.md#read-the-station-notes) with live TypeSafe System One predictions. Frame 3 shows DuckDB in Chromium. The other frames show terminal output.

![Jev matches the hand labels and distinguishes a closure at the reporting station from a cancelled plan and a closure elsewhere.](../jev-classification.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | `python3 -I scripts/classify_notes.py --offline` prints 24 rows from `config/hand-labels.json` with `yes`, `no`, or `unsettled` verdicts. | Compare four labels across six notes without an API key. |
| `02.png` | 12 s | `python3 -I scripts/classify_notes.py --check` reports six agreements per label in this run. | Live predictions can vary. |
| `03.png` | 14 s | All three notes match `regex_hit`. In the recording, `jev_prob` scores note 1 at `0.93`, note 2 at `0.04`, and note 3 at `0.03`. Only note 1 returns `true` for `jev`. | Note 2 reports a cancelled plan. Note 3 reports a closure at Utrecht, not Eindhoven. |
| `04.png` | 10 s | The terminal query finds two matches. `jev_stats()` reports six rows evaluated in one request. | This question asks about a closure anywhere. Frame 3 asks about the reporting station. |

## Reproduce the demo

Frame 1 needs only the [offline tools](../../../README.md#try-the-notes-offline). For frames 2 to 4, [configure `TYPESAFE_API_KEY`](../../../README.md#add-a-provider-only-when-you-need-it), [seed the lab](../../../README.md#seed-the-railway-data), and install `jev` with `task duckdb:install-ext`.

1. Run the offline classifier. Expect 3 `yes`, 20 `no`, and 1 `unsettled` verdict for note 5.
	```bash
	varlock run --inject vars --filter '!@sensitive' -- python3 -I scripts/classify_notes.py --offline
	```
2. Send the six notes to System One. A complete run saves 12 JSON files, one request and one response per note. `--check` reports agreement by label. A live `unsettled` verdict counts as neither agreement nor disagreement.
	```bash
	CONTEXTBASE_TASK=data:classify-notes varlock run --inject vars --filter 'PG_STORE,PG_DATABASE,NL_RAILWAY_DIR,JEV_REQUESTS_DIR,NOTE_LABELS_CSV,TYPESAFE_API_KEY,DUCKDB_AGENT_MODE' -- python3 -I scripts/classify_notes.py --check
	ls -1 data/jev-requests/ | head -n 6
	```
3. [Render the DuckDB startup file](../README.md#open-duckdb-directly). Launch the notebook with the provider key from Varlock and the token from Unity Catalog:
	```bash
	varlock run --inject vars --filter TYPESAFE_API_KEY -- sh -ec '
		UC_TOKEN="$(cat data/uc/etc/conf/token.txt)" \
			minipg run data/contextbase.pgdb -d app -- \
			duckdb -init data/duckdb-init.sql data/contextbase.duckdb -ui'
	```
4. Compare the keyword matches with `jev_prob` and `jev` in a notebook cell for frame 3.
	```sql
	LOAD jev;
	SELECT n.note_id,
	       n.station_code,
	       regexp_matches(n.body, '(?i)\bclos(ed|ure|e)\b') AS regex_hit,
	       round(jev_prob(
	         n.body,
	         'Does this note report an actual track or tunnel closure that occurred at ' || st.station_name || '?'
	       ), 3) AS jev_closure_prob,
	       jev(
	         n.body,
	         'Does this note report an actual track or tunnel closure that occurred at ' || st.station_name || '?'
	       ) AS jev_closure
	FROM pg.station_notes n
	JOIN uc.default.stations st USING (station_code)
	ORDER BY n.note_id;
	```
5. Exit the notebook. For frame 4, open a new terminal session with the same attachments and `-readonly` instead of `-ui`. This step makes another provider call.
	```bash
	varlock run --inject vars --filter TYPESAFE_API_KEY -- sh -ec '
		UC_TOKEN="$(cat data/uc/etc/conf/token.txt)" \
			minipg run data/contextbase.pgdb -d app -- \
			duckdb -readonly -init data/duckdb-init.sql data/contextbase.duckdb'
	```
	Run both queries in that session. `notes_scored` counts matches. `rows_evaluated` in `jev_stats()` counts the six notes evaluated.
	```sql
	LOAD jev;
	SELECT count(*) AS notes_scored FROM pg.station_notes
	WHERE jev(body, 'Does this note report an actual track closure?');
	SELECT jev_version() AS version, jev_stats() AS stats;
	```

## Capture and cleanup

Exit DuckDB with `.exit`. The queries leave the database files unchanged. Never record the key in screenshots or logs. If you exported `TYPESAFE_API_KEY` in your shell, unset it.
