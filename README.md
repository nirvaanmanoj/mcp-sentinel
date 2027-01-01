# MCP Sentinel

A security gateway that sits between AI agents and the tools they use over the
[Model Context Protocol](https://modelcontextprotocol.io).

Giving an AI agent direct access to files, databases or services means trusting every call it
makes. Sentinel puts a checkpoint in the middle: it identifies the caller, applies fixed rules,
asks a human about sensitive operations, and records what happened. The rules are deterministic. No
language model decides what is safe.

> **Status: early development.** Agents can connect through the gateway, which authenticates them,
> checks every call against the tool's schema and forwards valid ones to a sandbox. Policies, human
> approval and the audit log are not built yet, so **any valid key can use every tool**. See the
> [roadmap](docs/ROADMAP.md).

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

Open <http://localhost:8000/docs> to explore the API. Log in with `POST /api/v1/auth/login`, then
paste the token into **Authorize**.

## Connect an agent

Create a key with `POST /api/v1/api-keys`, then run the example agent (needs
[uv](https://docs.astral.sh/uv/)):

```bash
cd backend
SENTINEL_API_KEY=mcps_... uv run python ../examples/agent.py
```

It lists and reads files in the sandbox, then shows two invalid calls being refused. Any MCP client
that supports Streamable HTTP and custom headers can connect the same way:

- URL: `http://localhost:8000/mcp`
- Header: `Authorization: Bearer mcps_...`

The sandbox's files exist only in memory. It never touches real files, and restarting it resets them.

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

## Security design so far

- Agents and humans use separate credentials that are not interchangeable, so an agent cannot use
  its key to reach the API that controls it.
- Passwords are hashed with Argon2id. API keys and session tokens are stored only as hashes, and a
  key is shown once.
- Revoking a key, deactivating a user or changing a role takes effect on the next request.
- Password guessing is limited per account.
- Unknown tools, invalid arguments and undeclared arguments are refused before reaching a tool.
- The agent's key is never passed on to the tool server.

[Architecture and design decisions](docs/ARCHITECTURE.md)

## Built with

Python, FastAPI, SQLAlchemy, PostgreSQL, Docker and the official MCP Python SDK. A React
dashboard is planned.
