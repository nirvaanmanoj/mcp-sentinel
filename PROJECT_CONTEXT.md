# Project context

Current state for a new session. Rationale is in `docs/ARCHITECTURE.md`, acceptance criteria in
`docs/ROADMAP.md`, rules in `CLAUDE.md`.

**Purpose:** MCP Sentinel, a gateway that authenticates AI agents, applies deterministic policy to
their MCP tool calls, asks humans to approve sensitive ones, and audits everything.

## Status

- **Done:** M0 foundation; M1 backend, database, authentication; M2 sandbox and gateway;
  M3 policy engine; M4 human approval; M5 audit log.
- **Next:** M6, dashboard.
- **Last verified commit:** `e83fda3` (see `git log` for anything newer).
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
  forwards each call (`assess`, `call_tool`, `run_approved`) · `gateway/approval_tool.py`
  the `sentinel_check_approval` tool · `gateway/arguments.py` schema validation ·
  `gateway/tool_server.py` client to the tool server
- `policy/engine.py` pure `evaluate()` · `policy/model.py` policy definition and validation ·
  `policy/matching.py` wildcards · `policy/resources.py` defaults and canonical paths ·
  `policy/store.py` loads from the database
- `approvals/store.py` every approval state change
- `audit/recorder.py` writes events · `audit/redaction.py` what may be kept · `audit/queries.py`
  search, visibility, totals
- `api/` routes, `schemas.py`, `dependencies.py` · `db/models.py` tables

`backend/src/sentinel_sandbox/` is the separate sandbox program (`start-sandbox.sh`, port 8001 in
Compose). `examples/agent.py` is a demo client.

**Tables:** `users`, `user_sessions`, `api_keys` (migration `0001`); `policies` with six defaults (`0002`);
`approval_requests` (`0003`); `audit_events`, `audit_outcomes` with append-only triggers (`0004`).

## API (`/api/v1` unless noted)

| Endpoint | Access |
| --- | --- |
| `GET /health/live`, `GET /health/ready` (no prefix) | Public |
| `POST /auth/login` | Public |
| `POST /auth/logout`, `GET /auth/me`, `POST /auth/change-password` | Session |
| `GET, POST /users`, `PATCH /users/{id}` | Admin |
| `GET, POST /api-keys`, `DELETE /api-keys/{id}` | Admin (all keys), developer (own) |
| `GET /policies`, `POST /policies/test` (dry run) | Session |
| `POST /policies`, `PUT, DELETE /policies/{id}` | Admin |
| `GET /approvals`, `GET /approvals/{id}` | Admin (all), others (own) |
| `POST /approvals/{id}/approve`, `/reject` | Admin |
| `GET /audit/events`, `GET /audit/summary` | Admin (all), others (own) |
| `GET /gateway/identity` | API key |
| `/mcp` (no prefix; MCP Streamable HTTP) | API key |

Interactive docs: `/docs`.

## Environment variables

`DATABASE_URL`, `TOOL_SERVER_URL`, `TOOL_SERVER_TOKEN` (required; the token also on the sandbox),
`ENVIRONMENT`, `LOG_LEVEL`, `PATH_ARGUMENTS`, `APPROVAL_TTL_MINUTES`, `CORS_ORIGINS`, `SESSION_TTL_HOURS`,
`BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`. Container: `PORT`. Tests:
`TEST_DATABASE_URL`.

## Commands (in `backend/`)

```bash
uv sync
uv run ruff check . ../examples && uv run ruff format --check . ../examples && uv run mypy && uv run pytest
uv run alembic revision --autogenerate --rev-id 0005 -m "description"
```

Tests need PostgreSQL with role `sentinel` and database `sentinel_test`. Full stack: see README.

## Known limitations

- Held calls keep their full arguments in the database, since the approver must see them.
- Approval requests are never deleted.
- An administrator can approve calls made with their own key.
- Policies see only top-level text arguments named in `PATH_ARGUMENTS`.
- Simultaneous edits to one policy: the last one wins, without a warning.
- One tool server, set by environment variables. Its tool list is cached for 30 seconds.
- Sandbox files are shared by everyone and reset on restart.
- The password throttle is in memory: per process, reset on restart. Someone who knows an email
  can block that login for up to a minute at a time.
- No password reset by an administrator.
- Reactivating a user also re-enables their unrevoked API keys.
- The application's database role owns the audit tables, so it could remove their triggers. Use a
  separate role in M8.
- Logins, failed logins and `sentinel_check_approval` calls are not audited.
- Paths are stored in full in the audit log. Audit events are never deleted.

## Next steps (M6)

1. `frontend/`: React, TypeScript, Vite, Tailwind. Add lint, type check, tests and build to CI.
2. Login, and a session kept only as long as needed. Every view handles loading, empty and error.
3. Overview (`/audit/summary`, recent events), approvals queue with exact arguments and
   approve/reject, audit search with paging (`next_before`), policies with the dry run.
4. Users, and API keys (shown once). Hide what the role cannot do; the API still enforces it.
5. Playwright check of approve and reject against the full stack.

MCP SDK v2 traps:

- Input schemas are advertised but not enforced, and `params.arguments` can be `None`.
- A mounted app's lifespan does not run: `main.py` enters `GatewayEndpoint.run()`.
- An exception in a low-level handler becomes an opaque -32603. To explain a refusal to the
  agent, return `CallToolResult(is_error=True)`.
- Errors raised inside `async with Client(...)` surface wrapped in an `ExceptionGroup`.
- It uses `httpx2`, not `httpx`.
