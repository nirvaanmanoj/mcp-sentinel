# MCP Sentinel

A security gateway that sits between AI agents and the tools they use over the
[Model Context Protocol](https://modelcontextprotocol.io).

Giving an AI agent direct access to files, databases or services means trusting every call it
makes. Sentinel puts a checkpoint in the middle: it identifies the caller, applies fixed rules,
asks a human about sensitive operations, and records what happened. The rules are deterministic. No
language model decides what is safe.

> **Status: early development.** Agents can connect through the gateway, which authenticates them,
> applies configurable policies, holds sensitive calls for human approval and forwards permitted ones
> to a sandbox, recording everything in an append-only audit log. A dashboard shows and controls all
> of it. It is not deployed yet. See the [roadmap](docs/ROADMAP.md).

## Run it locally

You need Docker.

```bash
cp backend/.env.example backend/.env
```

Set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` (12 characters or more) in
`backend/.env`, then:

```bash
docker compose up --build
```

In a second terminal, start the dashboard (needs [Node.js](https://nodejs.org) 22 or newer):

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173> and sign in with that email and password. The API is described at
<http://localhost:8000/docs>.

## Connect an agent

Create a key under **API keys** in the dashboard, then run the example agent (needs
[uv](https://docs.astral.sh/uv/)):

```bash
cd backend
SENTINEL_API_KEY=mcps_... uv run python ../examples/agent.py
```

It reads a file, then shows calls being refused, including one that reaches for a restricted area
through a disguised path. Deleting a protected file needs approval, so the agent waits up to a minute
for you to decide under **Approvals**. Any MCP client that supports Streamable HTTP and custom headers
can connect the same way:

- URL: `http://localhost:8000/mcp`
- Header: `Authorization: Bearer mcps_...`

The sandbox's files exist only in memory. It never touches real files, and restarting it resets them.

## Policies

Every call is denied unless a policy allows it. If several match, the strictest wins: deny, then
require approval, then allow. Administrators manage policies in the dashboard or through
`/api/v1/policies`, and changes apply to the next call.

```json
{
  "name": "Approve deletions",
  "explanation": "Deleting a file cannot be undone, so a person must confirm it.",
  "effect": "require_approval",
  "roles": ["admin", "developer"],
  "tools": ["delete_file"],
  "paths": ["/public/**", "/projects/**"]
}
```

Policies can also test arguments (`equals`, `contains`, `longer_than`). To see what would happen to a
call without running it, use **Try a call** on the Policies page, or `POST /api/v1/policies/test`. A new installation starts with six
policies for the sandbox.

## Approvals

When a policy requires approval, the agent is told that its call is waiting. An administrator sees
the exact call under **Approvals** and approves or rejects it. The API offers the same under
`/api/v1/approvals`. On approval, Sentinel runs exactly the call that
was shown, at most once. Requests expire after an hour by default. The agent follows up with the
`sentinel_check_approval` tool.

## Audit log

Every tool call, approval and administrative change is recorded, including refused and failed calls.
Search with `GET /api/v1/audit/events` (filters: `search`, `decision`, `execution`, `actor`, `tool`,
`action`, `approval_id`, `since`, `until`) and get totals from `GET /api/v1/audit/summary`.
Administrators see everything; others see what concerns their own agents. Argument values other than
paths, numbers and flags are never stored in the log.

## Development

You need [uv](https://docs.astral.sh/uv/) and PostgreSQL with a database whose name ends in
`_test`. **Tests erase that database.**

```bash
cd backend
uv sync
uv run pytest
```

Tests use `postgresql://sentinel:sentinel@localhost/sentinel_test` unless `TEST_DATABASE_URL` is
set.

The end-to-end tests build everything, then run a real agent and a real browser against it:

```bash
cd e2e
npm ci && npm --prefix ../frontend ci && npx playwright install --only-shell chromium
./run.sh
```

## Security design so far

- Agents and humans use separate credentials that are not interchangeable, so an agent cannot use
  its key to reach the API that controls it.
- Passwords are hashed with Argon2id. API keys and session tokens are stored only as hashes, and a
  key is shown once.
- Revoking a key, deactivating a user or changing a role takes effect on the next request.
- Password guessing is limited per account.
- Policy decisions come from a pure function with no model, network or clock involved.
- Paths are resolved before they are judged, and the judged version is the one forwarded.
- No call runs without an audit record, and the database refuses to change or delete records.
- An approved call runs at most once, and only if it is still permitted at that moment.
- Unknown tools, invalid arguments and undeclared arguments are refused before reaching a tool.
- The agent's key is never passed on to the tool server.

[Architecture and design decisions](docs/ARCHITECTURE.md)

## Built with

Python, FastAPI, SQLAlchemy, PostgreSQL, Docker and the official MCP Python SDK. The dashboard uses
React, TypeScript, Vite and Tailwind CSS.
