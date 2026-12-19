"""Verify Auto Ontology reports coverage 0 for an out-of-scope question.

Usage: task ao:check-unanswerable [MCP_SESSION=SESSION] [QUESTION=...]

Uses the signed-in mcpc session when available, or the web-app API otherwise, and fails
closed (exit 1) in both paths whenever reported coverage is not 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import ao_client


# Require a numeric zero at data.coverage. Python treats False as an int equal to zero.
def verify_zero_coverage(payload: Any) -> None:
    data = payload.get("data") if isinstance(payload, dict) else None
    coverage = data.get("coverage") if isinstance(data, dict) else None
    if isinstance(coverage, bool) or not isinstance(coverage, (int, float)) or coverage != 0:
        raise ValueError(
            f"expected coverage 0 for unanswerable question, got {coverage!r}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify Auto Ontology reports coverage 0 for an out-of-scope question."
    )
    parser.add_argument("--mcp-session", default="", help="Preferred mcpc session name.")
    parser.add_argument("question", help="Out-of-scope question to check.")
    ns = parser.parse_args()
    try:
        payload = ao_client.check_answerable(ns.question, ns.mcp_session)
        print(json.dumps(payload, indent=2))
        verify_zero_coverage(payload)
    except (ValueError, ao_client.AOError) as e:
        sys.exit(f"check_unanswerable.py: {e}")


if __name__ == "__main__":
    main()
