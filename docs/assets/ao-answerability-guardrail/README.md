# Check whether the data covers a question

[All demos](../README.md) · [Lab setup](../../../README.md#prerequisites) · [Capture rules](../README.md#capture-rules)

Run `check_answerable` before generating SQL. A score of zero means no entities matched. A positive score still cannot establish that working from home caused a missed target.

![The catalog matches questions about departure targets but finds no matches for snack purchases. The Rotterdam matches do not establish a cause.](../ao-answerability-guardrail.gif)

| Frame filename | Suggested hold | What it shows | Caption (if needed) |
| --- | --- | --- | --- |
| `01.png` | 12 s | For the missed-target question, `check_answerable` returns `coverage: 1` and matches `Station Code` and `Target Departures` on `Station Target`. | The question matches the catalog. |
| `02.png` | 12 s | `mcpc` `check_answerable` on `"Which train passengers bought the most first-class snacks?"` returns `coverage: 0` with zero matched entities. | Out-of-scope questions fail closed with `coverage: 0`. |
| `03.png` | 12 s | The Rotterdam question gets `coverage: 1` and `uncovered_entities: null`. Only `Target Month` and `Target Departures` match. The separate snacks check exits `0`. | Matching target fields cannot establish why Rotterdam missed its target. |

## Reproduce the demo

Use [compiled tables](../ao-ontology-compilation/README.md) and a [connected MCP session](../ao-agent-discovery-mcp/README.md#connect-mcpc). The final script checks the snacks question, not the causal claim about Rotterdam.

1. Check an in-scope operational question:
	```bash
	mcpc --json @contextbase tools-call check_answerable \
		question:="Which Dutch megastations missed their March 2025 departure targets?"
	```
2. Check an out-of-scope question:
	```bash
	mcpc --json @contextbase tools-call check_answerable \
		question:="Which train passengers bought the most first-class snacks?"
	```
3. Check the untestable causal claim from note 6, and run the fail-closed check script:
	```bash
	mcpc --json @contextbase tools-call check_answerable \
		question:="Did commuters working from home cause Rotterdam Centraal to miss its departure target?"
	varlock run --inject vars --filter AO_APP_PORT,AO_ADMIN_EMAIL,AO_ADMIN_PASSWORD -- python3 -sE scripts/check_unanswerable.py --mcp-session @contextbase \
		"Which train passengers bought the most first-class snacks?"
	```

## Capture and cleanup

These terminal calls only check coverage. They leave no demo objects behind. When you finish, [stop the services](../../../README.md#stop-and-reset).
