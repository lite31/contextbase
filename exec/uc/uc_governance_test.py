from __future__ import annotations

import base64
import json
import pathlib
import stat
import tempfile
import unittest

import uc_check
import uc_reader
import uc_runner


class UCGovernanceTest(unittest.TestCase):
    def test_append_and_verify_audit_log_enforces_0600_and_zero_leaks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_path = pathlib.Path(td) / "audit.jsonl"
            turns = [
                ("plain", "allowed", True),
                ("first", "allowed", True),
                ("last", "allowed", True),
            ]
            for turn_id, snapshot in (("plain", None), ("first", 101), ("last", 202)):
                events = (None,) if snapshot is None else (None, "iceberg_read")
                for event in events:
                    record = uc_reader.build_audit_record(
                        turn_id=turn_id,
                        tables=["stations" if snapshot is None else "services"],
                        authorization="allowed",
                        duckdb_dispatched=True,
                        snapshot_id=snapshot,
                        event=event,
                    )
                    uc_reader.append_audit(record, log_path)
            self.assertEqual(stat.S_IMODE(log_path.stat().st_mode), 0o600)
            self.assertEqual(
                uc_check.verify_audit_log(log_path, turns, ("secret-token", "SELECT")), 5
            )
            with self.assertRaisesRegex(SystemExit, "leaked forbidden content"):
                uc_check.verify_audit_log(log_path, turns, ("services",))
            log_path.chmod(0o644)
            with self.assertRaisesRegex(SystemExit, "mode 0600"):
                uc_check.verify_audit_log(log_path, turns, ())

    def test_file_uri_to_path_accepts_file_and_rejects_non_file(self) -> None:
        self.assertEqual(
            uc_runner.file_uri_to_path("file:///tmp/uc%20store/tables/abc"),
            pathlib.Path("/tmp/uc store/tables/abc").resolve(),
        )
        with self.assertRaises(ValueError):
            uc_runner.file_uri_to_path("s3://bucket/table")

    def test_ephemeral_rsa_jwk_and_rs256_jwt_structure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            priv, jwk = uc_runner.generate_rsa_and_jwk(pathlib.Path(td))
            self.assertEqual(stat.S_IMODE(priv.stat().st_mode), 0o600)
            self.assertEqual(jwk["kty"], "RSA")
            self.assertEqual(jwk["alg"], "RS256")
            self.assertTrue(jwk["kid"] and jwk["n"] and jwk["e"])

            token = uc_runner.sign_rs256_jwt(
                priv,
                jwk["kid"],
                {"iss": "http://127.0.0.1:8084", "aud": "contextbase", "sub": uc_reader.READER},
            )
            parts = token.split(".")
            self.assertEqual(len(parts), 3)

            def decode_segment(seg: str) -> dict:
                pad = "=" * (-len(seg) % 4)
                return json.loads(base64.urlsafe_b64decode(seg + pad))

            self.assertEqual(decode_segment(parts[0])["alg"], "RS256")
            self.assertEqual(decode_segment(parts[0])["kid"], jwk["kid"])
            self.assertEqual(decode_segment(parts[1])["aud"], "contextbase")


if __name__ == "__main__":
    unittest.main()
