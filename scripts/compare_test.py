from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

import compare

SUMMARY = [
    {
        "station_code": "UT",
        "target_month": "2025-03-01",
        "actual_departures": 29070,
        "target_departures": 31000,
        "delta": -1930,
        "sla_status": "missed",
    },
    {
        "station_code": "shl",
        "target_month": "2025-03",
        "actual_departures": 20539,
        "target_departures": 20000,
        "delta": 539,
        "sla_status": "EXCEEDED",
    },
    {
        "station_code": "ASD",
        "target_month": "2025-03-01",
        "actual_departures": 20456,
        "target_departures": 21000,
        "delta": -544,
        "sla_status": "missed",
    },
    {
        "station_code": "RTD",
        "target_month": "2025-03-01T00:00:00.000",
        "actual_departures": 15741,
        "target_departures": 17000,
        "delta": -1259,
        "sla_status": "missed",
    },
    {
        "station_code": "EHV",
        "target_month": "2025-03-01T00:00:00.000",
        "actual_departures": 10704,
        "target_departures": 10500,
        "delta": 204,
        "sla_status": "exceeded",
    },
]

NOTES = [
    {"station_code": "UT", "label": "track_closure"},
    {"station_code": "ASD", "label": "staffing_shortage"},
    {"station_code": " asd ", "label": "severe_weather"},
    {"station_code": "asd", "label": "staffing_shortage"},
    {"station_code": "RTD", "label": None},
    {"station_code": "ZZZ", "label": "track_closure"},
]


class CompareTest(unittest.TestCase):
    def test_normalizes_station_codes_months_and_sorts_summary_rows(self) -> None:
        self.assertEqual(
            compare.compare(SUMMARY),
            [
                ("ASD", "2025-03", 20456, 21000, -544, "missed"),
                ("EHV", "2025-03", 10704, 10500, 204, "exceeded"),
                ("RTD", "2025-03", 15741, 17000, -1259, "missed"),
                ("SHL", "2025-03", 20539, 20000, 539, "exceeded"),
                ("UT", "2025-03", 29070, 31000, -1930, "missed"),
            ],
        )

    def test_rejects_empty_summary_and_duplicate_station_month_keys(self) -> None:
        with self.assertRaisesRegex(ValueError, "summary rows are empty"):
            compare.compare([])
        duplicate = [SUMMARY[0], {**SUMMARY[0], "station_code": "ut", "target_month": "2025-03"}]
        with self.assertRaisesRegex(ValueError, "duplicate summary row for UT 2025-03"):
            compare.compare(duplicate)

    def test_validate_structured_rejects_missing_sql_and_truncation(self) -> None:
        for payload, snippet in (
            (SUMMARY[:1], "structuredContent"),
            ({"sql": "", "rows": []}, "ran no SQL"),
            ({"sql": "", "rows": SUMMARY}, "ran no SQL"),
            ({"sql": "SELECT 1", "truncated": True, "rows": []}, "truncated"),
            ({"sql": "SELECT 1", "truncated": True, "rows": SUMMARY}, "truncated"),
            ({"sql": "SELECT 1", "rows": {}}, "expected rows list"),
            ({"sql": "SELECT 1", "rows": [{**SUMMARY[0], "target_month": "bad"}]}, "month 'bad'"),
        ):
            with (
                self.subTest(snippet=snippet),
                mock.patch.object(sys, "argv", ["compare.py"]),
                mock.patch.object(compare.ao_client, "ask_questions", return_value=[payload]),
                self.assertRaisesRegex(SystemExit, f"compare.py: .*{snippet}"),
            ):
                compare.main()

    def test_main_prints_one_row_per_station_with_distinct_labels(self) -> None:
        summary_reply = {"sql": "SELECT ...", "truncated": False, "rows": SUMMARY}
        notes_reply = {"sql": "SELECT ...", "truncated": False, "rows": NOTES}
        out = io.StringIO()
        with (
            mock.patch.object(
                sys, "argv", ["compare.py", "--notes", "--mcp-session", "@contextbase"]
            ),
            mock.patch.object(
                compare.ao_client, "ask_questions", return_value=[summary_reply, notes_reply]
            ),
            redirect_stdout(out),
        ):
            compare.main()
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "ASD 2025-03 20456 21000 -544 missed severe_weather,staffing_shortage",
                "EHV 2025-03 10704 10500 204 exceeded none",
                "RTD 2025-03 15741 17000 -1259 missed none",
                "SHL 2025-03 20539 20000 539 exceeded none",
                "UT 2025-03 29070 31000 -1930 missed track_closure",
            ],
        )


if __name__ == "__main__":
    unittest.main()
