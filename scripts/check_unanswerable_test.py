from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

import check_unanswerable


class CheckUnanswerableTest(unittest.TestCase):
    def test_rejects_nonzero_or_missing_coverage(self) -> None:
        for payload in (
            {"data": {"coverage": 0.5}},
            # ao_client removes the MCP envelope. Both transports must supply data.coverage.
            {"structuredContent": {"data": {"coverage": 0.0}}},
            {"coverage": 0},
            {"data": {"coverage": False}},
            {"data": {}},
        ):
            with self.assertRaises(ValueError) as ctx:
                check_unanswerable.verify_zero_coverage(payload)
            self.assertIn("expected coverage 0", str(ctx.exception))

    def test_main_accepts_any_flag_order_and_exits_on_nonzero(self) -> None:
        session = ["--mcp-session", "@contextbase"]
        for args, score in (
            ([*session, "snacks?"], 0),
            (["snacks?", *session], 0.0),
            (["snacks?", *session], 0.5),
        ):
            payload = {"data": {"coverage": score}}
            with (
                self.subTest(args=args, score=score),
                mock.patch.object(sys, "argv", ["check_unanswerable.py", *args]),
                mock.patch.object(
                    check_unanswerable.ao_client, "check_answerable", return_value=payload
                ) as ask,
                redirect_stdout(io.StringIO()) as out,
            ):
                if score == 0:
                    check_unanswerable.main()
                else:
                    with self.assertRaisesRegex(
                        SystemExit, "check_unanswerable.py: expected coverage 0 .*got 0.5"
                    ):
                        check_unanswerable.main()
                ask.assert_called_once_with("snacks?", "@contextbase")
                self.assertEqual(json.loads(out.getvalue()), payload)


if __name__ == "__main__":
    unittest.main()
