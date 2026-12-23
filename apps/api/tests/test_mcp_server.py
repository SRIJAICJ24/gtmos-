"""An AI assistant may drive GoPilot, but never approve or send anything.

GoPilot's central guarantee is that a person approves every draft and sends it
themselves. Letting an assistant operate the product is exactly where that would
quietly erode, so the limit is asserted here from the outside rather than
trusted to review: on the requests the server can make, on what it advertises,
and on what comes back from the real API over real HTTP.
"""

from __future__ import annotations

import io
import json
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from apps.api.app.main import app
from apps.api.app.repositories.fixture import repository
from services.mcp_server import client, main as mcp, tools

MODERN_META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}


def _roundtrip(messages: list[Any]) -> list[Any]:
    stdin = io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n")
    stdout = io.StringIO()
    mcp.serve(stdin=stdin, stdout=stdout)
    return [json.loads(line) for line in stdout.getvalue().splitlines()]


def _rpc(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    [response] = _roundtrip(
        [{"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}]
    )
    return response


def _call(name: str, **arguments: Any) -> tuple[Any, bool]:
    result = _rpc("tools/call", {"name": name, "arguments": arguments})["result"]
    text = result["content"][0]["text"]
    return (text if result["isError"] else json.loads(text)), result["isError"]


@pytest.fixture(scope="module")
def _served() -> Iterator[str]:
    """The real API on a real port, so the transport is tested too."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started
    yield f"http://127.0.0.1:{port}/api/v1"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def api(_served: str, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(client, "API_BASE", _served)
    return _served


# ------------------------------------------------------------- the never-acts gate


def test_the_complete_list_of_writes() -> None:
    """Adding a write is a product decision. Change this line only on purpose."""
    assert client.WRITE_REQUESTS == (
        ("POST", r"/accounts/import"),
        ("POST", r"/accounts/[A-Za-z0-9_-]{1,64}/research"),
        ("POST", r"/feedback"),
    )
    assert {verb for verb, _ in client.READ_REQUESTS} == {"GET"}


def test_every_route_that_approves_or_edits_is_out_of_reach() -> None:
    """Walk the API's own routes, so a new approval route is covered too."""
    reachable = {
        (method, path)
        for path, operations in app.openapi()["paths"].items()
        for method in (verb.upper() for verb in operations)
        if client.permitted(
            method, re.sub(r"\{\w+\}", "x1", path.removeprefix("/api/v1"))
        )
    }
    assert ("PATCH", "/api/v1/campaigns/{campaign_id}") not in reachable
    assert ("PATCH", "/api/v1/accounts/{account_id}/review") not in reachable
    # In demo mode the live-only research route is not mounted.
    assert reachable == {
        ("GET", "/api/v1/bootstrap"),
        ("GET", "/api/v1/accounts/{account_id}/opportunity-brief"),
        ("GET", "/api/v1/exports/accounts.csv"),
        ("POST", "/api/v1/accounts/import"),
        ("POST", "/api/v1/feedback"),
    }


@pytest.mark.parametrize(
    "account_id", ["../campaigns/camp_1", "x/review", "x?y=1", "x#y", "", "x\n", "a%2Fb"]
)
def test_an_id_cannot_steer_the_request_somewhere_else(account_id: str) -> None:
    assert not client.permitted("POST", f"/accounts/{account_id}/research")
    text, failed = _call("get_account_brief", account_id=account_id)
    assert failed and "not a valid id" in text


def test_all_traffic_goes_through_the_one_guarded_function() -> None:
    folder = Path(mcp.__file__).parent
    users = [
        path.name
        for path in folder.glob("*.py")
        if re.search(r"urlopen|http\.client|socket|subprocess", path.read_text("utf-8"))
    ]
    assert users == ["client.py"]


def test_no_tool_is_named_for_a_human_decision() -> None:
    forbidden = ("send", "email", "outreach", "promote", "campaign", "review", "delete")
    names = [tool["name"] for tool in mcp.advertised_tools()]
    assert not [name for name in names if any(word in name for word in forbidden)]
    # The only "approve" is exporting what a person already approved.
    assert [name for name in names if "approve" in name] == ["export_approved_accounts"]


def test_draft_text_is_never_handed_to_the_assistant(api: str) -> None:
    """Holding the text, it could send it with another tool and skip approval."""
    everything = json.dumps(
        [
            _call(name)[0]
            for name in ("top_accounts", "list_accounts", "export_approved_accounts")
        ]
    )
    drafts = 0
    for account in _call("list_accounts")[0]["accounts"]:
        everything += json.dumps(_call("get_account_brief", account_id=account["id"])[0])
        draft = repository.briefs[account["id"]].campaign
        if draft.body:
            drafts += 1
            assert draft.subject not in everything
            assert json.dumps(draft.body[:60])[1:-1] not in everything
    assert drafts >= 3, "the check needs real drafts to be meaningful"


def test_read_only_mode_removes_every_write(
    api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOPILOT_MCP_READ_ONLY", "1")
    advertised = mcp.advertised_tools()
    assert all(tool["annotations"]["readOnlyHint"] for tool in advertised)
    assert len(advertised) == len(tools.TOOLS) - 3
    assert _rpc("tools/call", {"name": "add_accounts"})["error"]["code"] == -32602
    with pytest.raises(client.RequestNotPermitted):
        client.request("POST", "/feedback", {})


def test_write_flags_match_the_hints_shown_to_users() -> None:
    for tool in tools.TOOLS:
        assert tool["annotations"]["readOnlyHint"] is not bool(tool.get("writes"))


# -------------------------------------------------------- the workflow, over HTTP


def test_top_accounts_recommends_only_what_the_evidence_supports(api: str) -> None:
    answer, failed = _call("top_accounts", limit=2)
    assert not failed
    assert [item["name"] for item in answer["contact_these"]] == ["NovaLedger", "SignalForge AI"]
    assert answer["more_ready"] >= 1
    for pick in answer["contact_these"]:
        for claim in pick["why_now"] + pick["why_it_fits"]:
            assert claim["evidence"], f"{claim['claim']} has no evidence"
            assert all(e["passage"] and e["source_url"] for e in claim["evidence"])
    assert {"Brightwave Analytics", "Harbor Ledger", "Quillfront"} <= {
        item["name"] for item in answer["not_ready"]
    }


def test_unknown_scores_are_words_not_zeros(api: str) -> None:
    accounts = {item["name"]: item for item in _call("list_accounts")[0]["accounts"]}
    assert accounts["Brightwave Analytics"]["fit"] == "Not determined"


def test_adding_a_company_then_flagging_it(api: str) -> None:
    before = {item["id"] for item in _call("list_accounts")[0]["accounts"]}
    company = {"name": "Mjölnir Söftware", "domain": "https://www.mjolnir-mcp-test.com/about"}
    added, failed = _call("add_accounts", companies=[company])
    assert not failed, added
    try:
        [new] = added["added"]
        assert new["name"] == "Mjölnir Söftware"
        assert new["domain"] == "mjolnir-mcp-test.com"
        assert "added-by-assistant" in repository.accounts[new["id"]].tags

        again, failed = _call("add_accounts", companies=[company])
        assert not failed
        assert again["added"] == [] and again["already_present"] == ["mjolnir-mcp-test.com"]

        # An unresearched company must not look like a bad one, or a ready one.
        [listed] = [
            item for item in _call("list_accounts")[0]["accounts"] if item["id"] == new["id"]
        ]
        assert listed["researched"] is False
        assert new["name"] not in json.dumps(_call("top_accounts", limit=10)[0]["contact_these"])

        account = repository.accounts[new["id"]]
        unchanged = (account.brief_state, account.review_status, account.scores.priority)
        flagged, failed = _call(
            "flag_account", account_id=new["id"], flag="wrong_company", reason="Different firm."
        )
        assert not failed and flagged["recorded"]
        assert unchanged == (
            account.brief_state, account.review_status, account.scores.priority
        )
    finally:
        for account_id in set(repository.accounts) - before:
            if repository.accounts[account_id].domain == "mjolnir-mcp-test.com":
                repository.accounts.pop(account_id)
                repository.briefs.pop(account_id)


def test_export_contains_only_what_a_person_approved(api: str) -> None:
    answer, failed = _call("export_approved_accounts")
    assert not failed
    approved = [a for a in repository.accounts.values()
                if a.review_status == "APPROVED" and a.workspace_id == repository.demo_workspace_id]
    assert answer["approved_accounts"] == len(approved)


def test_demo_mode_says_how_to_get_real_research(api: str) -> None:
    account_id = _call("list_accounts")[0]["accounts"][0]["id"]
    text, failed = _call("research_accounts", account_ids=[account_id])
    assert failed and "npx gopilot --reconfigure" in text


def test_a_refusal_is_not_reported_as_an_outage(api: str) -> None:
    """HTTPError subclasses URLError, so every 404 used to read as "unreachable"."""
    text, failed = _call("get_account_brief", account_id="acct_missing")
    assert failed and "Account not found" in text and "Could not reach" not in text
    text, failed = _call("add_accounts", companies=[{"name": "Local", "domain": "localhost"}])
    assert failed and "Could not reach" not in text and "row" in text


def test_an_outage_says_how_to_start_gopilot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "API_BASE", "http://127.0.0.1:9/api/v1")
    text, failed = _call("list_accounts")
    assert failed and "npx gopilot" in text


# ------------------------------------------------------------- research, live mode


def test_research_progress_is_tracked_without_server_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = {
        "id": "a1", "name": "Acme", "domain": "acme.com",
        "last_researched_at": "2026-01-01T00:00:00Z",
        "domain_validation": "CANONICALIZED_UNVERIFIED",
        "recommended_action": "Research official sources.",
        "scores": {"priority": 0, **{k: {"score": 0, "determined": False}
                                     for k in ("fit", "intent", "confidence")}},
    }
    posts: list[str] = []
    monkeypatch.setattr(client, "get_json", lambda _: {"mode": "live", "accounts": [account]})
    monkeypatch.setattr(client, "post_json", lambda path, body=None: posts.append(path) or {})

    started, _ = _call("research_accounts", account_ids=["a1", "a1"])
    assert posts == ["/accounts/a1/research"], "a repeated id must not queue twice"
    ids = [item["research_id"] for item in started["started"]]

    def status() -> str:
        answer, failed = _call("get_research_status", research_ids=ids)
        assert not failed
        assert answer["all_finished"] is (answer["results"][0]["status"] != "in_progress")
        return str(answer["results"][0]["status"])

    # Import already stamps last_researched_at, so its presence proves nothing.
    assert status() == "in_progress"
    account["last_researched_at"] = "2026-01-01T00:00:40Z"
    account["domain_validation"] = "VALIDATED"
    assert status() == "done"
    account["domain_validation"] = "UNVERIFIED"
    assert status() == "website_not_verified"
    account["recommended_action"] = f"{tools.RESEARCH_FAILED_PREFIX}; retry."
    assert status() == "failed"


def test_strings_shared_with_the_api_have_not_drifted() -> None:
    root = Path(__file__).parents[1] / "app"
    assert tools.RESEARCH_FAILED_PREFIX in (root / "services/live_research.py").read_text("utf-8")
    assert tools._NOT_RESEARCHED in (root / "repositories/postgres.py").read_text("utf-8")


# ------------------------------------------------------------------------ protocol


@pytest.mark.parametrize("version", mcp.HANDSHAKE_VERSIONS)
def test_handshake_agrees_on_the_clients_version(version: str) -> None:
    result = _rpc("initialize", {"protocolVersion": version})["result"]
    assert result["protocolVersion"] == version
    assert result["serverInfo"]["name"] == "gopilot"
    assert "tools" in result["capabilities"] and result["instructions"]


def test_handshake_offers_its_newest_version_to_an_unknown_client() -> None:
    result = _rpc("initialize", {"protocolVersion": "1999-01-01"})["result"]
    assert result["protocolVersion"] == mcp.HANDSHAKE_VERSIONS[0]


def test_clients_without_a_handshake_are_served() -> None:
    found = _rpc("server/discover", {"_meta": MODERN_META})["result"]
    assert found["supportedVersions"] == ["2026-07-28"]
    listed = _rpc("tools/list", {"_meta": MODERN_META})["result"]
    for result in (found, listed):
        assert result["resultType"] == "complete"
        assert result["ttlMs"] > 0 and result["cacheScope"] in {"public", "private"}
        assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "gopilot"


def test_an_unsupported_version_is_told_what_is_supported() -> None:
    meta = {**MODERN_META, "io.modelcontextprotocol/protocolVersion": "2099-01-01"}
    error = _rpc("tools/list", {"_meta": meta})["error"]
    assert error["code"] == -32022
    assert error["data"] == {"supported": ["2026-07-28"], "requested": "2099-01-01"}


def test_a_modern_request_missing_a_required_field_is_rejected() -> None:
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
    assert _rpc("tools/list", {"_meta": meta})["error"]["code"] == -32602


def test_notifications_get_no_reply_and_ping_gets_an_empty_one() -> None:
    assert _roundtrip([{"jsonrpc": "2.0", "method": "notifications/initialized"}]) == []
    assert _rpc("ping")["result"] == {}


def test_batches_and_broken_lines_do_not_stop_the_server() -> None:
    stdin = io.StringIO(
        '{broken\n[]\n"text"\n'
        '[{"jsonrpc":"2.0","id":1,"method":"ping"},{"jsonrpc":"2.0","method":"x"}]\n'
        '{"jsonrpc":"2.0","id":2,"method":"ping"}\n'
    )
    stdout = io.StringIO()
    mcp.serve(stdin=stdin, stdout=stdout)
    replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [r["error"]["code"] for r in replies[:3]] == [-32700, -32600, -32600]
    assert [r["id"] for r in replies[3]] == [1]
    assert replies[4]["id"] == 2


def test_tools_are_advertised_without_internal_fields() -> None:
    for tool in _rpc("tools/list")["result"]["tools"]:
        assert not {"handler", "writes"} & set(tool)
        assert tool["description"] and tool["inputSchema"]["type"] == "object"


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("check_entity_attachment", {}),
        ("add_accounts", {"companies": "acme.com"}),
        ("add_accounts", {"companies": ["acme.com"]}),
        ("add_accounts", {"companies": [{"name": "x", "domain": "y.com"}] * 51}),
        ("research_accounts", {"account_ids": [str(n) for n in range(11)]}),
        ("get_research_status", {"research_ids": "a1"}),
        ("flag_account", {"account_id": "a", "flag": "approve", "reason": "x"}),
        ("flag_account", {"account_id": "a", "flag": "not_relevant", "reason": " "}),
        ("top_accounts", {"limit": 0}),
    ],
)
def test_bad_arguments_are_explained_not_raised(name: str, arguments: dict[str, Any]) -> None:
    text, failed = _call(name, **arguments)
    assert failed and text.startswith(f"Invalid arguments for {name}")


# ------------------------------------------------------------- the differentiator


def test_entity_attachment_refuses_a_different_domain_with_the_same_name() -> None:
    """The optivian.ai / optivian.cloud case, through the protocol."""
    payload, failed = _call(
        "check_entity_attachment",
        target_name="Optivian",
        target_domain="optivian.ai",
        source_url="https://optivian.cloud/press/series-b",
        source_role="FIRST_PARTY",
        source_title="Optivian raises Series B",
        passage="Optivian today announced a $40M Series B.",
    )
    assert not failed
    assert payload["decision"] == "UNATTACHED_ENTITY_AMBIGUOUS"
    assert payload["identity_compatible"] is False
    assert payload["reason"]


def test_entity_attachment_accepts_the_verified_official_domain() -> None:
    payload, _ = _call(
        "check_entity_attachment",
        target_name="Optivian",
        target_domain="optivian.ai",
        source_url="https://optivian.ai/about",
        passage="Optivian builds developer tooling.",
    )
    assert payload["decision"] == "ATTACHED"
