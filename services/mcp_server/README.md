# GoPilot MCP server

Lets an AI assistant operate GoPilot over the Model Context Protocol: add
companies, research them, and say who is worth contacting and why, with sources.

Speaks MCP over stdio. No SDK dependency: the protocol surface needed here is
small enough that the standard library covers it.

## Connect it

```bash
npx gopilot mcp
```

Run in a terminal, that prints a config with this checkout's real paths. Paste it
into your assistant's MCP settings and keep GoPilot running. Demo mode
(`npx gopilot -y`) needs no keys and no Docker; researching real companies needs
live mode (`npx gopilot --reconfigure`).

## Tools

| tool | changes data | what it does |
|---|---|---|
| `top_accounts` | no | Who to contact and why, with evidence, and who is not ready and what they need. |
| `gtm_radar` | no | What happened at every watched company in the last 1 to 120 days, dated and sourced, and who is worth contacting because of it. |
| `add_accounts` | **yes** | Add up to 50 companies by name and website, tagged `added-by-assistant`. |
| `research_accounts` | **yes** | Start background research on up to 10. Returns a `research_id` for each. Live mode only. |
| `get_research_status` | no | `in_progress`, `done`, `failed` or `website_not_verified` for each `research_id`. |
| `list_accounts` | no | Every company with its scores. "Not determined" is never a zero. |
| `get_account_brief` | no | One brief: claims, passages, source URLs, unknowns, excluded evidence. |
| `flag_account` | **yes** | Save a note that a company looks wrong or irrelevant. Changes no state or score. |
| `export_approved_accounts` | no | CSV of the companies a person has approved. |
| `check_entity_attachment` | no | Whether a passage may support a claim about a company, or is about a different one. Needs nothing running. |

`check_entity_attachment` is useful to anyone building a retrieval pipeline,
whether or not they care about GTM. It is the
[entity-safety](../../packages/entity-safety) package behind a protocol.

## What bounds it

A person approves every draft and sends it themselves. Handing the product to an
assistant is exactly where that would quietly erode, so it is enforced rather
than documented:

- **A list of permitted requests.** [`client.py`](client.py) names every request
  the server can make: four reads and three writes. Approving or editing a draft
  and changing an account's state are `PATCH` requests, and none is on the list.
  Ids are matched strictly, so one cannot steer a request to another endpoint.
- **Drafts are not readable.** An assistant holding the text could send it with
  some other mail tool, and approval would be a formality. It is told only that a
  draft is waiting.
- **Website text is labelled as data.** Passages come from sites GoPilot does not
  control and could contain instructions aimed at the assistant. Results say so,
  but a label cannot guarantee how a model behaves. The list above is what limits
  the damage: at worst, unwanted companies, research jobs or flags.
- **Tests from the outside.** `apps/api/tests/test_mcp_server.py` walks the API's
  own routes and fails if any approval route becomes reachable, or if draft text
  appears in any tool's output.

What an assistant does with its *other* tools is outside this server's control.
Keep your assistant's confirmation prompts on.

### Configuration

| variable | default | meaning |
|---|---|---|
| `GOPILOT_MCP_READ_ONLY` | off | `1` removes every tool that changes data. |
| `GOPILOT_API_BASE` | `http://127.0.0.1:8000/api/v1` | Where the API is. |
| `GOPILOT_APP_URL` | `http://localhost:3000` | Used for links back to the app. |
| `GOPILOT_DEMO_USER` | `demo-user` | Identity when the API uses demo auth. |
| `GOPILOT_TOKEN` | — | Bearer token, when the API runs with OIDC instead. |
| `GOPILOT_WORKSPACE_ID` | your default | Which workspace to use, if you have several. |

### Protocol versions

2026-07-28, which has no handshake and carries the version on every request, and
the `initialize`-based versions 2025-11-25, 2025-06-18, 2025-03-26 and 2024-11-05.

## Trying it without a client

It is line-delimited JSON-RPC, so a pipe is enough:

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | npx gopilot mcp
```

The entity check, on the collision the gate exists to catch:

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"check_entity_attachment","arguments":{"target_name":"Optivian","target_domain":"optivian.ai","source_url":"https://optivian.cloud/press/series-b","source_role":"FIRST_PARTY","passage":"Optivian today announced a $40M Series B."}}}' \
  | npx gopilot mcp
```

Returns `UNATTACHED_ENTITY_AMBIGUOUS` — *"Different first-party domain has no
verified account relationship."* Same brand token, same industry, plausible
headline, wrong company.
