from __future__ import annotations

import unittest
from typing import Any

import semantic_input

WANTED = {
    "custom_prompts": ["Return station_code in every station answer."],
    "glossary": [
        {"name": "targeted station", "description": "Station in station_targets."},
        {"name": "existing term", "description": "New wording."},
    ],
    "terms": [
        {"name": "Note Label", "description": "Affirmative (> 0.7) calibrated label."},
    ],
}


class FakeCaller:
    def __init__(self) -> None:
        self.prompts: list[dict[str, Any]] = []
        self.glossary: list[dict[str, Any]] = [
            {"name": "existing term", "description": "Original wording."}
        ]
        self.terms = [{"id": "t-1", "name": "Note Label", "description": "Old desc"}]
        self.calls: list[tuple[str, str]] = []

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        self.calls.append((method, path))
        if method == "GET" and path == "/api/custom-prompts":
            return list(self.prompts)
        if method == "POST" and path == "/api/custom-prompts":
            item = {"id": f"p-{len(self.prompts) + 1}", "content": body["content"]}
            self.prompts.append(item)
            return item
        if method == "GET" and path == "/api/acronyms":
            return list(self.glossary)
        if method == "POST" and path == "/api/acronyms":
            self.glossary.append(dict(body))
            return body
        if method == "GET" and path.startswith("/api/terms?"):
            return {"terms": list(self.terms)}
        if method == "PATCH" and path == "/api/terms/t-1":
            self.terms[0]["description"] = body["description"]
            return self.terms[0]
        raise AssertionError(f"Unexpected call: {method} {path}")


class SemanticInputTest(unittest.TestCase):
    def test_apply_is_idempotent_and_preserves_modified_glossary(self) -> None:
        fake = FakeCaller()
        first = semantic_input.apply_semantic_input(WANTED, fake)
        self.assertIn("custom prompt created: p-1", first)
        self.assertIn("glossary entry created: targeted station", first)
        self.assertIn(
            "glossary entry 'existing term' exists with another description, left as it is",
            first,
        )
        self.assertIn("term description set: Note Label", first)
        self.assertEqual([p["content"] for p in fake.prompts], WANTED["custom_prompts"])
        self.assertEqual(
            fake.glossary,
            [
                {"name": "existing term", "description": "Original wording."},
                WANTED["glossary"][0],
            ],
        )
        self.assertEqual(fake.terms[0]["description"], "Affirmative (> 0.7) calibrated label.")

        fake.calls.clear()
        second = semantic_input.apply_semantic_input(WANTED, fake)
        self.assertIn(
            "custom prompt exists: Return station_code in every station answer....", second
        )
        self.assertIn("glossary entry exists: targeted station", second)
        self.assertIn("term description unchanged: Note Label", second)
        writes = [c for c in fake.calls if c[0] in ("POST", "PATCH")]
        self.assertEqual(writes, [])

    def test_missing_compiled_term_fails_closed(self) -> None:
        for terms in ([], [{"id": "t-1", "name": "Note Label Count", "description": "Other"}]):
            fake = FakeCaller()
            fake.terms = terms
            with (
                self.subTest(terms=terms),
                self.assertRaisesRegex(RuntimeError, "no term named 'Note Label'"),
            ):
                semantic_input.apply_semantic_input(WANTED, fake)
            self.assertNotIn("PATCH", [method for method, _ in fake.calls])


if __name__ == "__main__":
    unittest.main()
