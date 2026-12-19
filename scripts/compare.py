"""Print March 2025 Dutch Railways SLA variances from Auto Ontology, optionally joined with note labels.

Usage:
  task ao:compare [NOTES=1] [MCP_SESSION=@contextbase]

Queries Auto Ontology via the active mcpc session when signed in, or through the
signed-in web-app API otherwise. Summary rows come from station_sla_summary
(station_code, target_month, actual_departures, target_departures, delta, sla_status).
Note rows have station_code and label.
"""
# Design: DuckDB supplies one summary per station and month. MiniPG supplies
# labels by station only. Group them before joining so two labels at ASD
# still produce one row. This join assumes the single month in the fixture.

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from typing import Any

import ao_client

MONTH = "%Y-%m"

# Checklist: if the rollup columns change, update SUMMARY_QUESTION and
# _index_summary together. NOTES_QUESTION supplies the keys for _labels_by_station.
SUMMARY_QUESTION = (
    "What is the March 2025 SLA summary for each station in station_sla_summary? "
    "Return station_code, target_month, actual_departures, target_departures, delta, and sla_status."
)
NOTES_QUESTION = (
    "Which affirmative note labels were reported for each station in station_notes and note_labels? "
    "Return station_code and label."
)


# Require SQL and a row list for each answer. Truncated notes could make
# a station with labels appear to have none.
def validate_structured(result: Any, source: str) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        raise ValueError(f"{source}: expected a structuredContent object")
    if not result.get("sql"):
        raise ValueError(
            f"{source}: ask_question ran no SQL, so ask again. Its answer: {str(result.get('answer', ''))[:300]}"
        )
    if result.get("truncated"):
        raise ValueError(
            f"{source}: ask_question truncated the rows, so the comparison would be incomplete"
        )
    rows = result.get("rows")
    if not isinstance(rows, list):
        raise ValueError(f"{source}: expected rows list in structuredContent")
    return rows


def _station_code(value: Any) -> str:
    return str(value).strip().upper()


# Dates, timestamps, and month strings share the YYYY-MM prefix. Normalize
# before checking for duplicates so different spellings cannot hide a second row.
def key(station_code: Any, month: Any) -> tuple[str, str]:
    code = _station_code(station_code)
    if not code:
        raise ValueError(
            f"station {station_code!r}, month {month!r}: expected a non-empty station code"
        )
    try:
        ym = datetime.strptime(str(month)[:7], MONTH).strftime(MONTH)
    except ValueError:
        raise ValueError(
            f"station {station_code!r}, month {month!r}: expected a station code and month such as 2025-03"
        ) from None
    return code, ym


def _labels_by_station(notes: list[dict[str, Any]]) -> dict[str, set[str]]:
    labels: dict[str, set[str]] = {}
    for r in notes:
        if r.get("label"):
            code = _station_code(r["station_code"])
            labels.setdefault(code, set()).add(str(r["label"]))
    return labels


def _index_summary(
    summary: list[dict[str, Any]],
) -> dict[tuple[str, str], tuple[int, int, int, str]]:
    if not summary:
        raise ValueError("summary rows are empty")

    indexed: dict[tuple[str, str], tuple[int, int, int, str]] = {}
    for r in summary:
        k = key(r["station_code"], r["target_month"])
        if k in indexed:
            raise ValueError(f"duplicate summary row for {k[0]} {k[1]}")
        indexed[k] = (
            int(r["actual_departures"]),
            int(r["target_departures"]),
            int(r["delta"]),
            str(r["sla_status"]).strip().lower(),
        )
    return indexed


def compare(
    summary: list[dict[str, Any]],
    notes: list[dict[str, Any]] | None = None,
) -> list[tuple[Any, ...]]:
    """Return one sorted row per rollup entry: station_code, month, actual, target, delta, status[, labels]."""
    labels = _labels_by_station(notes or [])
    indexed = _index_summary(summary)
    rows: list[tuple[Any, ...]] = []
    for (code, month), metrics in sorted(indexed.items()):
        row: tuple[Any, ...] = (code, month, *metrics)
        # None omits the column. An empty answer still prints "none" for every station.
        if notes is not None:
            row += (",".join(sorted(labels.get(code, ()))) or "none",)
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Print March 2025 Dutch Railways SLA variances from Auto Ontology."
    )
    parser.add_argument("--notes", action="store_true", help="Include calibrated note labels.")
    parser.add_argument("--mcp-session", default="", help="Preferred mcpc session name.")
    ns = parser.parse_args()

    questions = [SUMMARY_QUESTION, NOTES_QUESTION] if ns.notes else [SUMMARY_QUESTION]
    try:
        answers = ao_client.ask_questions(questions, ns.mcp_session)
        parsed = [validate_structured(ans, q[:60]) for ans, q in zip(answers, questions)]
        rows = compare(parsed[0], parsed[1] if ns.notes else None)
    except (ValueError, KeyError, TypeError, ao_client.AOError) as e:
        sys.exit(f"compare.py: {e}")

    for row in rows:
        print(*row)


if __name__ == "__main__":
    main()
