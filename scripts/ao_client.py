"""Shared Auto Ontology web-app client (Better Auth, JSON, SSE chat) and mcpc helpers."""
# Design: choose the transport before sending a question. If mcpc cannot list
# tools, sign in to the web app instead. Once a tool call starts, report its
# failure without submitting the question a second time over HTTP.

from __future__ import annotations

import contextlib
import http.cookiejar
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Generator
from typing import Any


class AOError(RuntimeError):
    """Raised when an Auto Ontology HTTP, SSE, or mcpc operation fails."""


def app_url() -> str:
    try:
        return f"http://127.0.0.1:{os.environ['AO_APP_PORT']}"
    except KeyError:
        raise AOError("Missing AO_APP_PORT. Run the client through Varlock.") from None


# SQL returns a list containing one JSON records string. Kumo returns the rows directly.
def parse_rows(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list) and len(raw) == 1 and isinstance(raw[0], str):
        try:
            raw = json.loads(raw[0])
        except json.JSONDecodeError:
            return []
    if not isinstance(raw, list):
        return []
    return [row for row in raw if isinstance(row, dict)]


def parse_sse_answer(lines: list[str]) -> dict[str, Any]:
    """Extract the final structured result from /api/chat/completions SSE lines."""
    # Teacher: Auto Ontology sends one JSON event per SSE data line. A ping
    # keeps the connection open. [DONE] ends the stream even if no result arrived.
    answer: dict[str, Any] | None = None
    for raw_line in lines:
        line = raw_line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "error":
            raise AOError(f"Auto Ontology error: {event.get('message') or 'unknown'}")
        if kind == "result":
            ans = event.get("answer") or {}
            # Only the MCP adapter slices rows at MAX_ROWS. compare.py checks
            # this flag on both transports before it joins the answers.
            answer = {
                "answer": str(ans.get("response") or ""),
                "sql": str(ans.get("sql_code") or ""),
                "rows": parse_rows(ans.get("sql_response_from_db")),
                "truncated": False,
            }
    if answer is None:
        raise AOError("Auto Ontology stream ended without a result event")
    return answer


# A successful tools-list is enough to select MCP. It cannot guarantee a tool call will succeed.
def mcpc_ready(session: str) -> bool:
    if not session:
        return False
    try:
        res = subprocess.run(
            ["mcpc", "--json", session, "tools-list"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        return False
    return res.returncode == 0


# Invoke one mcpc --json tool call and return the parsed JSON object, raising AOError on failure.
# Uses a 900s timeout because LLM text-to-SQL synthesis and DB execution can take several minutes.
def mcpc_call(session: str, tool: str, *args: str) -> dict[str, Any]:
    res = subprocess.run(
        ["mcpc", "--json", "--timeout", "900", session, "tools-call", tool, *args],
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        raise AOError(f"mcpc {tool} failed: {res.stderr.strip()[:300]}")
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError as e:
        raise AOError(f"mcpc {tool} returned invalid JSON: {e}") from None
    if not isinstance(payload, dict):
        raise AOError(f"mcpc {tool} returned unexpected payload")
    return payload


class AOClient:
    """Signed-in Better Auth client for the Auto Ontology web app."""

    def __init__(self, base_url: str, email: str, password: str) -> None:
        self.base_url = base_url
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.call("POST", "/api/auth/sign-in/email", {"email": email, "password": password})

    @classmethod
    def from_env(cls) -> AOClient:
        try:
            email, password = os.environ["AO_ADMIN_EMAIL"], os.environ["AO_ADMIN_PASSWORD"]
        except KeyError as e:
            raise AOError(f"Missing {e.args[0]}. Run the client through Varlock.") from None
        return cls(app_url(), email, password)

    @contextlib.contextmanager
    def _open(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        accept: str | None = None,
        timeout: int = 30,
    ) -> Generator[Any, None, None]:
        # Send Origin matching APP_URL so Better Auth's trustedOrigins CSRF check accepts non-browser requests.
        headers = {"content-type": "application/json", "origin": self.base_url}
        if accept:
            headers["accept"] = accept
        request = urllib.request.Request(
            self.base_url + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers=headers,
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                yield response
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:300]
            raise AOError(f"{method} {path} returned {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise AOError(f"cannot reach {self.base_url}: {e.reason}") from None

    # The sign-in request and subsequent JSON calls share the same cookie jar.
    def call(self, method: str, path: str, body: Any = None, *, timeout: int = 30) -> Any:
        with self._open(method, path, body, timeout=timeout) as response:
            return json.load(response)

    # Keep the HTTP timeout aligned with AUTO_ONTOLOGY_MCP_TIMEOUT_S in compose.ao.yaml.
    def ask_question(self, question: str) -> dict[str, Any]:
        with self._open(
            "POST",
            "/api/chat/completions",
            {"question": question},
            accept="text/event-stream",
            timeout=300,
        ) as response:
            lines = [raw.decode("utf-8", errors="replace") for raw in response]
        return parse_sse_answer(lines)


# Keep transport diagnostics off stdout. check_unanswerable.py writes JSON there.
def _use_mcpc(mcp_session: str) -> bool:
    if mcpc_ready(mcp_session):
        print(f"ao_client: transport=mcpc session={mcp_session}", file=sys.stderr)
        return True
    reason = f" ({mcp_session} not ready)" if mcp_session else ""
    print(f"ao_client: transport=http url={app_url()}{reason}", file=sys.stderr)
    return False


# Require structuredContent. The tool's display text cannot supply the fields callers validate.
def _unwrap_structured(payload: dict[str, Any], label: str) -> dict[str, Any]:
    structured = payload.get("structuredContent")
    if not isinstance(structured, dict):
        raise AOError(f"{label}: expected a tool result with a structuredContent object")
    return structured


# Return answers in request order. compare.py expects the summary first and notes second.
# Auto Ontology runs one chat job at a time, so send the questions sequentially.
def ask_questions(questions: list[str], mcp_session: str) -> list[dict[str, Any]]:
    """Run one or more text-to-SQL questions via active mcpc session or signed-in HTTP API."""
    if _use_mcpc(mcp_session):
        return [
            _unwrap_structured(
                mcpc_call(mcp_session, "ask_question", f"question:={q}"), q[:60]
            )
            for q in questions
        ]
    client = AOClient.from_env()
    return [client.ask_question(q) for q in questions]


def check_answerable(question: str, mcp_session: str) -> dict[str, Any]:
    """Run entity-coverage check via active mcpc session or signed-in HTTP API."""
    if _use_mcpc(mcp_session):
        return _unwrap_structured(
            mcpc_call(mcp_session, "check_answerable", f"question:={question}"),
            question[:60],
        )
    result = AOClient.from_env().call(
        "POST", "/api/question-entity-coverage", {"question": question}, timeout=300
    )
    if not isinstance(result, dict):
        raise AOError("/api/question-entity-coverage returned unexpected payload")
    return result
