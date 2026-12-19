from __future__ import annotations

import csv
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import classify_notes as cn


class ClassifyNotesTest(unittest.TestCase):
    def test_verdict_three_band_boundaries(self) -> None:
        self.assertEqual(cn.verdict(0.71, 0.7, 0.3), "yes")
        self.assertEqual(cn.verdict(0.70, 0.7, 0.3), "unsettled")
        self.assertEqual(cn.verdict(0.52, 0.7, 0.3), "unsettled")
        self.assertEqual(cn.verdict(0.30, 0.7, 0.3), "unsettled")
        self.assertEqual(cn.verdict(0.29, 0.7, 0.3), "no")

    def test_runtime_config_reads_env_at_call_time(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "PG_STORE": "data/test.pgdb",
                "PG_DATABASE": "testdb",
                "JEV_REQUESTS_DIR": "data/test-req",
                "NOTE_LABELS_CSV": "data/test.csv",
                "NL_RAILWAY_DIR": "data/test-nl",
            },
            clear=False,
        ):
            cfg = cn.runtime_config()
        data = Path(__file__).resolve().parents[1] / "data"
        self.assertEqual(cfg.pg_store, data / "test.pgdb")
        self.assertEqual(cfg.pg_database, "testdb")
        self.assertEqual(cfg.requests_dir, data / "test-req")
        self.assertEqual(cfg.labels_csv, data / "test.csv")
        self.assertEqual(cfg.nl_railway_dir, data / "test-nl")

    def test_write_offline_csv_matches_loader_schema_and_policy(self) -> None:
        fixture = json.loads(cn.HAND_LABELS.read_text())
        buf = io.StringIO()
        with redirect_stdout(buf):
            cn.write_offline_csv(fixture)
        raw_csv = buf.getvalue()
        self.assertNotIn("\r\n", raw_csv)
        rows = list(csv.reader(io.StringIO(raw_csv)))
        self.assertEqual(rows[0], ["note_id", "label", "probability", "verdict"])
        self.assertEqual(len(rows) - 1, 24)
        self.assertCountEqual(
            [(int(n), label, value) for n, label, _, value in rows[1:]],
            [(r["note_id"], r["label"], r["expected"]) for r in fixture["labels"]],
        )
        affirmative = [r for r in rows[1:] if r[3] == "yes"]
        unsettled = [r for r in rows[1:] if r[3] == "unsettled"]
        self.assertEqual(len(affirmative), 3)
        self.assertEqual(len(unsettled), 1)
        self.assertEqual(unsettled[0][:2], ["5", "severe_weather"])

    def test_check_publishes_only_accepted_labels(self) -> None:
        labels = json.loads(cn.HAND_LABELS.read_text())["labels"]
        answers: dict[int, dict[str, dict[str, float]]] = {}
        for row in labels:
            answers.setdefault(row["note_id"], {})[row["label"]] = {"noul": row["probability"]}
        # A live score can be unsettled even when the reference verdict is settled.
        answers[1]["severe_weather"]["noul"] = 0.52
        notes = "note_id,station_code,noted_on,body\n" + "".join(
            f"{n},UT,2025-03-01,Note {n}\n" for n in range(1, 7)
        )
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "labels.csv"
            csv_path.write_text("previous labels")
            cfg = cn.Config(Path(tmp), "app", Path(tmp), csv_path, Path(tmp))
            with (
                mock.patch.dict(os.environ, TYPESAFE_API_KEY="test"),
                mock.patch.object(sys, "argv", ["classify_notes.py", "--check"]),
                mock.patch.object(cn, "runtime_config", return_value=cfg),
                mock.patch.object(cn, "load_stations", return_value={"UT": "Utrecht"}),
                mock.patch.object(cn, "query_readonly_csv", return_value=notes),
                mock.patch.object(cn, "ask") as ask,
            ):
                for score, exit_code in [(0.05, 1), (0.96, 0)]:
                    answers[1]["track_closure"]["noul"] = score
                    ask.side_effect = [
                        json.dumps({"answers": answers[n]}).encode() for n in range(1, 7)
                    ]
                    with (
                        redirect_stdout(io.StringIO()) as out,
                        self.assertRaises(SystemExit) as ctx,
                    ):
                        cn.main()
                    self.assertEqual(ctx.exception.code, exit_code)
                    if exit_code:
                        self.assertIn("disagree: note 1 track_closure", out.getvalue())
                        self.assertEqual(csv_path.read_text(), "previous labels")
                    else:
                        self.assertIn("track_closure: 6 of 6 agree", out.getvalue())
                        self.assertIn("unsettled: note 5 severe_weather", out.getvalue())

            published = csv_path.read_text().splitlines()
            self.assertEqual(
                published[:5],
                [
                    "note_id,label,probability,verdict",
                    "1,track_closure,0.96,yes",
                    "1,labor_disruption,0.04,no",
                    "1,severe_weather,0.52,unsettled",
                    "1,staffing_shortage,0.05,no",
                ],
            )
            self.assertCountEqual(
                published[5:],
                [
                    f"{r['note_id']},{r['label']},{r['probability']},{r['expected']}"
                    for r in labels
                    if r["note_id"] != 1
                ],
            )


if __name__ == "__main__":
    unittest.main()
