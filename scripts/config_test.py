import json
import os
import secrets
import subprocess
import unittest
from pathlib import Path


def load(task: str, **overrides: str) -> subprocess.CompletedProcess[str]:
    # Exercise a fresh checkout, independent of the developer's keys and cached passwords.
    return subprocess.run(
        ["varlock", "load", "--agent", "--path", ".env.schema", "--skip-cache"],
        cwd=Path(__file__).resolve().parents[1],
        env={
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
            "CONTEXTBASE_TASK": task,
            **overrides,
        },
        text=True,
        capture_output=True,
    )


class ConfigTest(unittest.TestCase):
    def test_nvidia_key_only_supplies_model_verification(self) -> None:
        marker = secrets.token_hex(16)
        result = load("verify:models", NVIDIA_API_KEY=marker)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout).get("DEFAULT_MODELS_API_KEY"))
        self.assertFalse(marker in result.stdout + result.stderr)

        startup = load("ao:up", NVIDIA_API_KEY=marker)
        self.assertNotEqual(startup.returncode, 0)
        self.assertIn("DEFAULT_MODELS_API_KEY", startup.stderr)

    def test_rejects_schema_that_seed_sql_does_not_target(self) -> None:
        result = load("data:seed", UC_SCHEMA="sandbox")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("UC_SCHEMA", result.stderr)

    def test_keyless_diagnostics_and_port_override(self) -> None:
        result = load("ao:diagnostics", UC_PORT="18083")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["UC_PORT"], 18083)
        invalid = load("uc:up", UC_PORT="65536")
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("UC_PORT", invalid.stderr)

    def test_each_live_task_requires_only_its_own_key_and_masks_it(self) -> None:
        for task, key in [
            ("ao:up", "DEFAULT_MODELS_API_KEY"),
            ("data:classify-notes", "TYPESAFE_API_KEY"),
        ]:
            with self.subTest(task=task):
                missing = load(task)
                self.assertNotEqual(missing.returncode, 0)
                self.assertIn(key, missing.stderr)
                marker = secrets.token_hex(16)
                result = load(task, **{key: marker})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(marker in result.stdout + result.stderr)
