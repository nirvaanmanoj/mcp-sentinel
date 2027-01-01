# Project context

Current state for a new session. Rationale is in `docs/ARCHITECTURE.md`, acceptance criteria in
`docs/ROADMAP.md`, rules in `CLAUDE.md`.

**Purpose:** MCP Sentinel, a gateway that authenticates AI agents, applies deterministic policy to
their MCP tool calls, asks humans to approve sensitive ones, and audits everything.

## Status

- **Done:** M0 foundation; M1 backend, database, authentication; M2 sandbox and gateway.
- **Next:** M3, policy engine.
- **Last verified commit:** `f663ba6` (see `git log` for anything newer).
- **GitHub:** https://github.com/nirvaanmanoj/mcp-sentinel, default branch `main`. CI runs on every push.
- **Deployment:** none. URLs: none.

## Stack

Python 3.13 in Docker (3.12+ supported), FastAPI 0.170, SQLAlchemy 2.1 async, psycopg 3.3,
Alembic 1.20, Pydantic 2.14, argon2-cffi, PostgreSQL 17 in Compose and CI, uv, ruff, mypy strict,
pytest with anyio. Exact versions: `backend/uv.lock`. MCP SDK `mcp` 2.4,
jsonschema. To add in M6: React, Vite, Tailwind.

## Code map (`backend/src/sentinel/`)

- `main.py` app factory · `config.py` settings · `bootstrap.py` first admin · `middleware.py`
  request IDs and access log · `logging.py` JSON logs
- `auth/service.py` credentials to identities · `auth/credentials.py` hashing ·
  `auth/permissions.py` role permissions · `auth/throttle.py` password guessing limit
- `gateway/endpoint.py` MCP server and key check at `/mcp` · `gateway/service.py` decides and
  forwards each call (policy goes in `_process`) · `gateway/arguments.py` schema validation ·
  `gateway/tool_server.py` client to the tool server
- `api/` routes, `schemas.py`, `dependencies.py` · `db/models.py` tables

`backend/src/sentinel_sandbox/` is the separate sandbox program (`start-sandbox.sh`, port 8001 in
Compose). `examples/agent.py` is a demo client.

**Tables:** `users`, `user_sessions`, `api_keys` (migration `0001`).

## API (`/api/v1` unless noted)

| Endpoint | Access |
| --- | --- |
| `GET /health/live`, `GET /health/ready` (no prefix) | Public |
| `POST /auth/login` | Public |
| `POST /auth/logout`, `GET /auth/me`, `POST /auth/change-password` | Session |
| `GET, POST /users`, `PATCH /users/{id}` | Admin |
| `GET, POST /api-keys`, `DELETE /api-keys/{id}` | Admin (all keys), developer (own) |
| `GET /gateway/identity` | API key |
| `/mcp` (no prefix; MCP Streamable HTTP) | API key |

Interactive docs: `/docs`.

## Environment variables

`DATABASE_URL`, `TOOL_SERVER_URL`, `TOOL_SERVER_TOKEN` (required; the token also on the sandbox),
`ENVIRONMENT`, `LOG_LEVEL`, `CORS_ORIGINS`, `SESSION_TTL_HOURS`,
`BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`. Container: `PORT`. Tests:
`TEST_DATABASE_URL`.

## Commands (in `backend/`)

```bash
uv sync
uv run ruff check . ../examples && uv run ruff format --check . ../examples && uv run mypy && uv run pytest
uv run alembic revision --autogenerate --rev-id 0002 -m "description"
```

Tests need PostgreSQL with role `sentinel` and database `sentinel_test`. Full stack: see README.

## Known limitations

- **No tool permissions until M3:** any valid key, even a viewer's, can call every tool.
- One tool server, set by environment variables. Its tool list is cached for 30 seconds.
- Sandbox files are shared by everyone and reset on restart.
- The password throttle is in memory: per process, reset on restart. Someone who knows an email
  can block that login for up to a minute at a time.
- No password reset by an administrator.
- Reactivating a user also re-enables their unrevoked API keys.
- User and key administration is not audited: access logs show the request but not who made it.

## Next steps (M3)

1. `policies` table and migration: roles, tools, path patterns, argument conditions, effect,
   explanation, enabled.
2. `policy/`: a pure function from policies and a request to a decision with a reason. Strictest
   effect wins, no match means DENY.
3. Canonicalise paths before matching, and forward the canonical value.
4. Call it from `GatewayService._process`. Until M4, REQUIRE_APPROVAL must refuse the call.
5. Policy API for administrators, and default policies covering the demo scenarios.

MCP SDK v2 traps:

- Input schemas are advertised but not enforced, and `params.arguments` can be `None`.
- A mounted app's lifespan does not run: `main.py` enters `GatewayEndpoint.run()`.
- An exception in a low-level handler becomes an opaque -32603. To explain a refusal to the
  agent, return `CallToolResult(is_error=True)`.
- Errors raised inside `async with Client(...)` surface wrapped in an `ExceptionGroup`.
- It uses `httpx2`, not `httpx`.
