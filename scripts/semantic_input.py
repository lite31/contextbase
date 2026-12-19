"""Apply config/semantic-input.json to Auto Ontology: custom prompts, glossary, and term descriptions.

Usage: task ao:semantic-input

Signs in to the web app with AO_APP_PORT, AO_ADMIN_EMAIL and AO_ADMIN_PASSWORD from Varlock.
Creates missing custom prompts and glossary entries (leaving differing glossary descriptions
intact), and updates compiled term descriptions only when they differ. Safe to rerun.
"""

from __future__ import annotations

import json
import pathlib
import sys
import urllib.parse
from collections.abc import Callable
from typing import Any

import ao_client

SEMANTIC_INPUT = pathlib.Path(__file__).resolve().parent.parent / "config/semantic-input.json"


# Return one status line per item after all three steps succeed. Each API
# write stands on its own. If a term is missing, earlier writes still apply.
# Compile the tables and rerun to finish without replacing local glossary edits.
def apply_semantic_input(
    wanted: dict[str, Any],
    call: Callable[..., Any],
) -> list[str]:
    return [
        *_apply_custom_prompts(wanted.get("custom_prompts", []), call),
        *_apply_glossary(wanted.get("glossary", []), call),
        *_apply_compiled_terms(wanted.get("terms", []), call),
    ]


def _apply_custom_prompts(prompts: list[str], call: Callable[..., Any]) -> list[str]:
    messages: list[str] = []
    stored_prompts = {p["content"] for p in call("GET", "/api/custom-prompts")}
    for content in prompts:
        if content in stored_prompts:
            messages.append(f"custom prompt exists: {content[:60]}...")
        else:
            created = call("POST", "/api/custom-prompts", {"content": content})
            messages.append(f"custom prompt created: {created['id']}")
    return messages


def _apply_glossary(entries: list[dict[str, str]], call: Callable[..., Any]) -> list[str]:
    messages: list[str] = []
    glossary = {a["name"]: a["description"] for a in call("GET", "/api/acronyms")}
    for entry in entries:
        name = entry["name"]
        if name not in glossary:
            call("POST", "/api/acronyms", entry)
            messages.append(f"glossary entry created: {name}")
        elif glossary[name] == entry["description"]:
            messages.append(f"glossary entry exists: {name}")
        else:
            messages.append(
                f"glossary entry {name!r} exists with another description, left as it is"
            )
    return messages


def _apply_compiled_terms(entries: list[dict[str, str]], call: Callable[..., Any]) -> list[str]:
    messages: list[str] = []
    for entry in entries:
        name = entry["name"]
        # /api/terms?query= is a case-insensitive substring filter, so require an exact name match.
        found = call("GET", "/api/terms?" + urllib.parse.urlencode({"query": name}))
        term = next((t for t in found["terms"] if t["name"] == name), None)
        if term is None:
            raise RuntimeError(f"no term named {name!r}. Compile the tables first.")
        if term["description"] == entry["description"]:
            messages.append(f"term description unchanged: {name}")
        else:
            call("PATCH", f"/api/terms/{term['id']}", {"description": entry["description"]})
            messages.append(f"term description set: {name}")
    return messages


def main() -> None:
    try:
        wanted = json.loads(SEMANTIC_INPUT.read_text())
        client = ao_client.AOClient.from_env()
        for line in apply_semantic_input(wanted, client.call):
            print(line)
    except (RuntimeError, ao_client.AOError) as e:
        sys.exit(f"semantic_input.py: {e}")


if __name__ == "__main__":
    main()
