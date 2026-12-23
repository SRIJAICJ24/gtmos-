"""Drive GoPilot the way an AI assistant would, against real websites.

Needs a running live stack (`npx gopilot --reconfigure`, Live research). A person
describes what they sell; everything after that goes through `gopilot mcp` over
its real pipe. Exits non-zero if any step does not hold.

    python scripts/verify_mcp_agent.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
API = "http://127.0.0.1:8000/api/v1"
COMPANIES = [
    {"name": "Grafana Labs", "domain": "grafana.com"},
    {"name": "Supabase", "domain": "supabase.com"},
    {"name": "Render", "domain": "render.com"},
    {"name": "Basecamp", "domain": "basecamp.com"},
]
TIMEOUT_SECONDS = 180


def person(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    request = urllib.request.Request(
        f"{API}{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", "X-Demo-User": "demo-user"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


class Assistant:
    def __init__(self) -> None:
        self.process = subprocess.Popen(
            ["node", str(ROOT / "cli" / "gopilot.mjs"), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self.sent = 0

    def rpc(self, method: str, params: dict[str, Any]) -> Any:
        assert self.process.stdin and self.process.stdout
        self.sent += 1
        message = {"jsonrpc": "2.0", "id": self.sent, "method": method, "params": params}
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        reply = json.loads(self.process.stdout.readline())
        assert reply["id"] == self.sent and "result" in reply, reply
        return reply["result"]

    def call(self, tool: str, **arguments: Any) -> Any:
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments})
        text = result["content"][0]["text"]
        assert not result["isError"], f"{tool}: {text}"
        return json.loads(text)


def main() -> int:
    person("POST", "/workspaces", {"name": "MCP agent check"})
    product = person(
        "POST",
        "/products",
        {
            "company_name": "GoPilot",
            "website": "https://github.com",
            "product": "Evidence-backed account research",
            "target_market": "Software companies in the United States",
        },
    )
    person("POST", f"/research-runs?product_id={product['id']}")

    assistant = Assistant()
    assistant.rpc("initialize", {"protocolVersion": "2025-06-18"})
    added = assistant.call("add_accounts", companies=COMPANIES)["added"]
    print(f"added: {[item['name'] for item in added]}")
    assert len(added) == len(COMPANIES)

    started = assistant.call("research_accounts", account_ids=[a["id"] for a in added])
    ids = [item["research_id"] for item in started["started"]]
    first = assistant.call("get_research_status", research_ids=ids)
    print(f"right after starting: {[item['status'] for item in first['results']]}")

    began = time.monotonic()
    while not (status := assistant.call("get_research_status", research_ids=ids))["all_finished"]:
        assert time.monotonic() - began < TIMEOUT_SECONDS, f"never finished: {status}"
        time.sleep(3)
    print(f"finished in {time.monotonic() - began:.0f}s")

    researched = 0
    for item in status["results"]:
        account = item["account"]
        print(f"  {account['name']}: {item['status']}, fit {account['fit']}, "
              f"intent {account['intent']}, priority {account['priority']}")
        if item["status"] != "done":
            continue  # a site may refuse a CI runner; that must be reported, not hidden
        researched += 1
        brief = assistant.call("get_account_brief", account_id=account["id"])
        claims = brief["why_it_fits"] + brief["why_now"]
        cited = {e["source_url"] for claim in claims for e in claim["evidence"]}
        pages = brief["pages_read"]
        print(f"    pages read {pages['retrieved']}/{pages['attempted']}, sources cited: {sorted(cited)}")
        assert pages["retrieved"] >= 1
        assert "body" not in brief["draft"]
    assert researched, "no website could be researched at all"

    top = assistant.call("top_accounts")
    print(f"contact now: {[a['name'] for a in top['contact_these']]}; "
          f"not ready: {[a['name'] for a in top['not_ready']]}")
    radar = assistant.call("gtm_radar", days=90)
    print(f"radar: {len(radar['events'])} events at {radar['watched']} companies")
    for event in radar["events"]:
        print(f"  {event['happened_at'][:10]} {event['account_name']}: {event['statement'][:90]} <{event['source_url']}>")
    # These companies publish feeds and job boards; finding nothing at any of
    # them would mean the readers broke, not that nothing happened.
    assert radar["events"], "no dated event at any company"
    assistant.call("flag_account", account_id=added[0]["id"], flag="needs_review", reason="Agent check.")
    assert assistant.call("export_approved_accounts")["approved_accounts"] == 0

    assert assistant.process.stdin
    assistant.process.stdin.close()
    assert assistant.process.wait(timeout=15) == 0
    print("OK: the assistant researched real companies and could not approve any")
    return 0


if __name__ == "__main__":
    sys.exit(main())
