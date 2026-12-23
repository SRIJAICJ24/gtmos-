"""The MCP server's only route to the GoPilot API.

An AI assistant drives this server, and it reads text from websites GoPilot does
not control. So the limit on what it can do is a list of permitted requests, not
an instruction asking it to behave. Anything not on the list raises before a
socket is opened.

Approving or editing a draft and changing an account's state are `PATCH`
requests. No `PATCH` appears here, so no tool can be written, or tricked, into
approving anything without editing this list -- and `test_mcp_server.py` fails
if it changes.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

API_BASE = os.getenv("GOPILOT_API_BASE", "http://127.0.0.1:8000/api/v1")
APP_URL = os.getenv("GOPILOT_APP_URL", "http://localhost:3000")

_ID = r"[A-Za-z0-9_-]{1,64}"

READ_REQUESTS: tuple[tuple[str, str], ...] = (
    ("GET", r"/bootstrap"),
    ("GET", rf"/accounts/{_ID}/opportunity-brief"),
    ("GET", r"/briefing\?days=\d{1,3}"),
    # Contains only accounts a person has already approved in the app.
    ("GET", r"/exports/accounts\.csv"),
)
WRITE_REQUESTS: tuple[tuple[str, str], ...] = (
    ("POST", r"/accounts/import"),
    ("POST", rf"/accounts/{_ID}/research"),
    # Records an opinion for a person to look at. Changes no state or score.
    ("POST", r"/feedback"),
)


class ApiUnavailable(RuntimeError):
    """The GoPilot API is not reachable."""


class ApiRefused(RuntimeError):
    """The API answered, and the answer was no."""


class RequestNotPermitted(RuntimeError):
    """The request is not on the list. This is a bug, never a user error."""


def read_only() -> bool:
    """Operators can switch every write off without touching code."""
    return os.getenv("GOPILOT_MCP_READ_ONLY", "").strip().lower() in {"1", "true", "yes"}


def permitted(method: str, path: str) -> bool:
    allowed = READ_REQUESTS if read_only() else READ_REQUESTS + WRITE_REQUESTS
    return any(
        method == verb and re.fullmatch(pattern, path) for verb, pattern in allowed
    )


def _explain(status: int, body: str) -> str:
    try:
        detail = json.loads(body).get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, dict):
        issues = "; ".join(
            f"row {item.get('row')}: {item.get('message')}"
            for item in detail.get("issues", [])
            if isinstance(item, dict)
        )
        detail = issues or detail.get("message") or json.dumps(detail)
    elif isinstance(detail, list):
        detail = "; ".join(
            str(item.get("msg", item)) if isinstance(item, dict) else str(item)
            for item in detail
        )
    return f"GoPilot refused the request ({status}): {detail or 'no reason given'}"


def request(method: str, path: str, body: dict[str, Any] | None = None) -> str:
    if not permitted(method, path):
        raise RequestNotPermitted(f"{method} {path} is not a permitted request")
    outgoing = urllib.request.Request(
        f"{API_BASE}{path}",
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
    )
    outgoing.add_header("Accept", "application/json, text/csv")
    if body is not None:
        outgoing.add_header("Content-Type", "application/json")
    # Demo mode identifies the caller with a header; with OIDC enabled the
    # client supplies a bearer token instead.
    token = os.getenv("GOPILOT_TOKEN")
    if token:
        outgoing.add_header("Authorization", f"Bearer {token}")
    else:
        outgoing.add_header("X-Demo-User", os.getenv("GOPILOT_DEMO_USER", "demo-user"))
    workspace = os.getenv("GOPILOT_WORKSPACE_ID")
    if workspace:
        outgoing.add_header("X-Workspace-Id", workspace)
    try:
        with urllib.request.urlopen(outgoing, timeout=30) as response:  # noqa: S310
            return str(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # HTTPError is a URLError, so this must come first: "no such account"
        # used to be reported as "could not reach the API".
        raise ApiRefused(
            _explain(exc.code, exc.read().decode("utf-8", errors="replace"))
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ApiUnavailable(
            f"Could not reach the GoPilot API at {API_BASE} ({exc}). "
            "Start it with `npx gopilot -y` -- demo mode needs no keys."
        ) from exc


def get_json(path: str) -> Any:
    return json.loads(request("GET", path))


def post_json(path: str, body: dict[str, Any] | None = None) -> Any:
    return json.loads(request("POST", path, body))
