# MCP Sentinel

A security gateway that sits between AI agents and the tools they use over the
[Model Context Protocol](https://modelcontextprotocol.io).

Giving an AI agent direct access to files, databases or services means trusting every call it
makes. Sentinel puts a checkpoint in the middle: it identifies the caller, applies fixed rules,
asks a human about sensitive operations, and records what happened. The rules are deterministic. No
language model decides what is safe.

> **Status: early development.** The backend foundation works: accounts, roles, API keys and login.
> The gateway itself is next, so Sentinel does not yet intercept tool calls. See the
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

[Architecture and design decisions](docs/ARCHITECTURE.md)

## Built with

Python, FastAPI, SQLAlchemy, PostgreSQL and Docker. The official MCP Python SDK and a React
dashboard are coming next.
