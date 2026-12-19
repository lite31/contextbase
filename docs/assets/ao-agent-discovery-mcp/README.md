# Connect an MCP client and inspect the catalog

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

The Caddy proxy in [`config/ao/Caddyfile`](../../../config/ao/Caddyfile) makes OAuth discovery agree with the Better Auth issuer. These terminal captures show how to find the tables behind a term without querying `INFORMATION_SCHEMA`.

![The MCP client lists nine tools and finds three station terms even though the readiness check reports SQL execution unavailable.](../ao-agent-discovery-mcp.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | `curl` inspects both `.well-known/oauth-protected-resource/mcp` on `:3203` and `.well-known/oauth-authorization-server/api/auth` on `:3200`, confirming aligned issuer metadata under RFC 8414 Section 3.3. | Caddy proxy aligns OAuth protected-resource and authorization-server metadata. |
| `02.png` | 10 s | `mcpc @contextbase tools-list` lists all 9 MCP tools (`ask_question`, `check_answerable`, `check_readiness`, `describe_table`, `get_sql_attribute`, `get_term`, `get_term_columns`, `get_term_sql_attributes`, `search_terms`). | Signed-in `mcpc` session exposes all 9 ontology and query tools. |
| `03.png` | 12 s | `check_readiness` reports `ready: false` and `can_execute_sql: false`. `search_terms` still finds three station terms. | A searchable catalog does not establish that SQL can run. |
| `04.png` | 12 s | The `get_term_columns` summary shows 11 columns of `station_sla_summary`. The `describe_table` excerpt shows a saved query and the term relationships. | Term and table IDs refer to different objects. |

## Reproduce the demo

Start [Auto Ontology](../README.md#auto-ontology-and-mcp). For term searches, [compile the tables](../ao-ontology-compilation/README.md) first.

### Connect mcpc

1. Check that the first response's `authorization_servers` includes the second response's `issuer`, `http://127.0.0.1:3200/api/auth`:
	```bash
	curl -fsS http://127.0.0.1:3203/.well-known/oauth-protected-resource/mcp | python3 -m json.tool
	curl -fsS http://127.0.0.1:3200/.well-known/oauth-authorization-server/api/auth | python3 -m json.tool
	```
2. Sign in through the browser and connect the named session. If `@contextbase` is already connected, run only `tools-list`.
	```bash
	mcpc login http://127.0.0.1:3203/mcp
	mcpc connect http://127.0.0.1:3203/mcp @contextbase
	mcpc @contextbase tools-list
	```
3. Check readiness and search for station terms. If the response lists a missing connection as in frame 3, check the connections in **Data** before asking for SQL. You can still inspect the terms.
	```bash
	mcpc --json @contextbase tools-call check_readiness
	mcpc --json @contextbase tools-call search_terms query:=station
	```
4. Replace `TERM_ID` with the ID of **Station SLA Summary** in the search results. Inspect its columns. Then replace `TABLE_ID` with the ID of the physical `station_sla_summary` table. The term and table have separate IDs.
	```bash
	mcpc --json @contextbase tools-call get_term term_id:='TERM_ID'
	mcpc --json @contextbase tools-call get_term_columns term_id:='TERM_ID'
	mcpc --json @contextbase tools-call describe_table table_id:='TABLE_ID'
	```

## Capture and cleanup

The discovery calls are read-only. Leave tokens in the local `mcpc` credential store. Keep `@contextbase` active for the other MCP demos. When you finish, [stop the services](../../../README.md#stop-and-reset).
