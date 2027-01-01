# Project context

Current state for a new session. Rationale is in `docs/ARCHITECTURE.md`, acceptance criteria in
`docs/ROADMAP.md`, rules in `CLAUDE.md`.

**Purpose:** MCP Sentinel, a gateway that authenticates AI agents, applies deterministic policy to
their MCP tool calls, asks humans to approve sensitive ones, and audits everything.

## Status

- **Done:** M0 foundation, M1 backend, database and authentication.
- **Next:** M2, sandbox MCP server and gateway.
- **Last verified commit:** `d75c8a8` (see `git log` for anything newer).
- **GitHub:** https://github.com/nirvaanmanoj/mcp-sentinel, default branch `main`. CI runs on every push.
- **Deployment:** none. URLs: none.

## Stack

Python 3.13 in Docker (3.12+ supported), FastAPI 0.170, SQLAlchemy 2.1 async, psycopg 3.3,
Alembic 1.20, Pydantic 2.14, argon2-cffi, PostgreSQL 17 in Compose and CI, uv, ruff, mypy strict,
pytest with anyio. Exact versions: `backend/uv.lock`. To add: `mcp` 2.x (2.4.1 reviewed) in M2;
React, Vite and Tailwind in M6.

## Code map (`backend/src/sentinel/`)

- `main.py` app factory · `config.py` settings · `bootstrap.py` first admin · `middleware.py`
  request IDs and access log · `logging.py` JSON logs
- `auth/service.py` credentials to identities · `auth/credentials.py` hashing ·
  `auth/permissions.py` role permissions · `auth/throttle.py` password guessing limit
- `api/` routes, `schemas.py`, `dependencies.py` · `db/models.py` tables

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

Interactive docs: `/docs`.

## Environment variables

`DATABASE_URL` (required), `ENVIRONMENT`, `LOG_LEVEL`, `CORS_ORIGINS`, `SESSION_TTL_HOURS`,
`BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`. Container: `PORT`. Tests:
`TEST_DATABASE_URL`.

## Commands (in `backend/`)

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
uv run alembic revision --autogenerate --rev-id 0002 -m "description"
```

Tests need PostgreSQL with role `sentinel` and database `sentinel_test`. Full stack: see README.

## Known limitations

- The password throttle is in memory: per process, reset on restart. Someone who knows an email
  can block that login for up to a minute at a time.
- No password reset by an administrator.
- Reactivating a user also re-enables their unrevoked API keys.
- User and key administration is not audited: access logs show the request but not who made it.

## Next steps (M2)

1. `sandbox/`: MCP server with `list_files`, `read_file`, `write_file`, `delete_file` over an
   in-memory filesystem. Require a shared secret so only the gateway can call it.
2. `gateway/`: low-level `mcp.server.lowlevel.Server` with `on_list_tools` and `on_call_tool`,
   mounted in FastAPI at `/mcp`, forwarding through `mcp.Client`.
3. Authenticate with a `TokenVerifier` that calls `authenticate_api_key`.
4. Validate arguments with JSON Schema 2020-12 before forwarding.

MCP SDK v2 traps, from its docs:

- Input schemas are advertised but not enforced, and `params.arguments` can be `None`.
- A mounted app's lifespan does not run: enter `session_manager.run()` in FastAPI's lifespan.
- Without `transport_security=`, any host other than localhost gets a 421.
- `stateless_http=True` avoids sticky sessions for older clients.
- An exception in a low-level handler becomes an opaque -32603. To explain a refusal to the
  agent, return `CallToolResult(is_error=True)`.
- It uses `httpx2`, not `httpx`.
