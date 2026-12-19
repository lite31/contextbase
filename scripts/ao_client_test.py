from __future__ import annotations

import io
import json
import os
import unittest
import urllib.error
from contextlib import redirect_stderr
from email.message import Message
from unittest import mock

import ao_client


class AOClientTest(unittest.TestCase):
    def test_parse_sse_answer_raises_ao_error_on_error_or_missing_result(self) -> None:
        with self.assertRaisesRegex(ao_client.AOError, "boom"):
            ao_client.parse_sse_answer(['data: {"type": "error", "message": "boom"}\n'])
        with self.assertRaisesRegex(ao_client.AOError, "without a result"):
            ao_client.parse_sse_answer(["data: [DONE]\n"])

    def test_ask_questions_dispatches_to_mcpc_and_unwraps_envelope(self) -> None:
        answers = [{"sql": "SELECT 1", "rows": [{"x": 1}]}, {"sql": "SELECT 2", "rows": []}]
        err = io.StringIO()
        with (
            mock.patch.object(ao_client, "mcpc_ready", return_value=True),
            mock.patch.object(ao_client.subprocess, "run") as run,
            mock.patch.object(ao_client.urllib.request, "build_opener") as http,
            redirect_stderr(err),
        ):
            run.side_effect = [
                mock.Mock(returncode=0, stdout=json.dumps({"structuredContent": answer}))
                for answer in answers
            ]
            results = ao_client.ask_questions(["q1", "q2"], "@contextbase")
        http.return_value.open.assert_not_called()
        self.assertEqual(results, answers)
        self.assertEqual(
            [call.args[0][-4:] for call in run.call_args_list],
            [
                ["@contextbase", "tools-call", "ask_question", f"question:={q}"]
                for q in ("q1", "q2")
            ],
        )
        self.assertIn("transport=mcpc session=@contextbase", err.getvalue())

    def test_ask_questions_falls_back_to_single_http_client(self) -> None:
        def stream(sql: str, rows: list) -> io.BytesIO:
            answer = {"sql_code": sql, "sql_response_from_db": rows}
            event = json.dumps({"type": "result", "answer": answer})
            return io.BytesIO(
                f': ping\ndata: {{"type":"step"}}\ndata: {event}\ndata: [DONE]\n'.encode()
            )

        targets = [{"station_code": "UT", "target_month": "2025-03-01", "target_departures": 31000}]
        predictions = [{"station_code": "ASD", "prediction": 0.8}]
        opener = mock.Mock()
        opener.open.side_effect = [
            io.BytesIO(b"{}"),
            stream("SELECT * FROM station_targets", [json.dumps(targets)]),
            stream("SELECT * FROM predictions", predictions),
        ]
        err = io.StringIO()
        with (
            mock.patch.dict(
                os.environ,
                AO_APP_PORT="4321",
                AO_ADMIN_EMAIL="a@example.com",
                AO_ADMIN_PASSWORD="test",
            ),
            mock.patch.object(ao_client, "mcpc_ready", return_value=False),
            mock.patch.object(ao_client.urllib.request, "build_opener", return_value=opener),
            redirect_stderr(err),
        ):
            results = ao_client.ask_questions(["q1", "q2"], "@contextbase")
        login, first, second = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual(login.full_url, "http://127.0.0.1:4321/api/auth/sign-in/email")
        self.assertEqual([json.loads(r.data)["question"] for r in (first, second)], ["q1", "q2"])
        self.assertEqual(
            [r["sql"] for r in results],
            ["SELECT * FROM station_targets", "SELECT * FROM predictions"],
        )
        self.assertEqual([r["rows"] for r in results], [targets, predictions])
        self.assertIn("transport=http url=http://127.0.0.1:4321", err.getvalue())
        self.assertIn("@contextbase not ready", err.getvalue())

    def test_ask_question_surfaces_http_error_body(self) -> None:
        http_err = urllib.error.HTTPError(
            "http://127.0.0.1:3200/api/chat/completions",
            500,
            "Internal Server Error",
            Message(),
            io.BytesIO(b"backend exploded"),
        )
        fake_opener = mock.MagicMock()
        fake_opener.open.side_effect = [io.BytesIO(b"{}"), http_err]
        with mock.patch.object(ao_client.urllib.request, "build_opener", return_value=fake_opener):
            client = ao_client.AOClient("http://127.0.0.1:3200", "admin@example.com", "pw")
            with self.assertRaises(ao_client.AOError) as ctx:
                client.ask_question("how many departures?")
        self.assertIn("backend exploded", str(ctx.exception))

    def test_check_answerable_unwraps_mcpc_envelope_and_fails_closed(self) -> None:
        mcp_reply = {"structuredContent": {"data": {"coverage": 0.0}}}
        with (
            mock.patch.object(ao_client, "mcpc_ready", return_value=True),
            mock.patch.object(ao_client, "mcpc_call", return_value=mcp_reply),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(
                ao_client.check_answerable("snacks?", "@contextbase"),
                {"data": {"coverage": 0.0}},
            )

        with (
            mock.patch.object(ao_client, "mcpc_ready", return_value=True),
            mock.patch.object(ao_client, "mcpc_call", return_value={"data": {"coverage": 0.0}}),
            redirect_stderr(io.StringIO()),
            self.assertRaises(ao_client.AOError),
        ):
            ao_client.check_answerable("snacks?", "@contextbase")


if __name__ == "__main__":
    unittest.main()
