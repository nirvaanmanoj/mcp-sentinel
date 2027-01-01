# Architecture

Sections marked *(planned)* describe the intended design, not existing code. See
[ROADMAP.md](ROADMAP.md) for progress.

## Overview

```mermaid
flowchart LR
    Agent["AI agent<br/>(any MCP client)"] -- "MCP over HTTP<br/>API key" --> Gateway
    Human["Administrator"] --> Dashboard["React dashboard"]
    Dashboard -- "REST<br/>session token" --> API

    subgraph Backend["Sentinel backend (one FastAPI process)"]
        Gateway["MCP gateway<br/>/mcp"] --> Pipeline["Validate → Policy → Approval → Audit"]
        API["Management API<br/>/api/v1"]
    end

    Pipeline -- "only if permitted" --> Sandbox["Sandbox MCP server<br/>virtual files"]
    Pipeline <--> DB[("PostgreSQL")]
    API <--> DB
```

To the agent, Sentinel is an MCP server. To the tools, it is an MCP client. Agents need no
special code: they connect to Sentinel's URL instead of the tool server's.

## Life of a tool call

Steps 1, 2, 3 and forwarding work today. Steps 4 to 6, approvals and stored outcomes are planned
(milestones 3–5); until then, outcomes go to the log.

1. **Authenticate.** API key → user → role. Failure: HTTP 401.
2. **Identify the tool.** Unknown tools are denied.
3. **Validate arguments** against the tool's JSON Schema. The MCP SDK v2 advertises schemas but
   does not enforce them, so the gateway does. Arguments the schema does not declare are refused.
4. **Normalise resources.** Paths are made canonical *before* matching, so `/public/../secret`
   is judged as `/secret`. The canonical value is also what gets forwarded.
5. **Evaluate policy** to get ALLOW, DENY or REQUIRE_APPROVAL, with a reason.
6. **Write the audit event.** If this fails, the call is not forwarded.
7. **Act.** Forward, refuse, or create a pending approval.
8. **Record the outcome** and duration.

### Policy evaluation *(planned)*

A policy has match conditions (roles, tools, path patterns, argument conditions), an effect and
an explanation. Among matching policies the strictest effect wins:
**DENY > REQUIRE_APPROVAL > ALLOW**, and no match means DENY. Order never matters, so adding an
ALLOW can never silently cancel a DENY.

### Approvals *(planned)*

Waiting for a human can outlast any HTTP request, so the agent is answered at once with a
"pending" result and a request ID. On approval, the *gateway* runs the exact arguments it stored,
and the agent fetches the result through a gateway tool. The agent never resends the call, so it
cannot swap the arguments after approval. Replay protection: pending → approved → executing is a
conditional database update that only one caller can win. Requests expire, and policy is evaluated
again before execution.

## Decisions

**One backend process for gateway and API.** They share policies, approvals and the database, and
free hosting favours one service. They stay separate packages, so they can be split later.

**Two credentials that are not interchangeable.** Sessions are for humans and work only on the
management API. API keys are for agents and work only on the gateway. An agent holding even an
administrator's key cannot approve its own request or edit policies.

**Different hashes for different secrets.** Passwords are guessable, so they use Argon2id, which
is slow by design. Keys and session tokens are 256 random bits, which no one can guess, so a fast
SHA-256 is safe and can be indexed.

**Database sessions instead of JWTs.** A JWT stays valid until it expires. A database session
ends at once on logout, password change or deactivation, which a security product needs. The cost
is one indexed query per request.

**Bearer header instead of a cookie.** The frontend and API will be on different sites, where
browsers increasingly block cookies. A header also rules out cross-site request forgery. The cost
is that an XSS bug could read the token, so sessions are short and the dashboard will ship a strict
Content Security Policy.

**Role permissions in code, tool permissions in data.** What an administrator can do in the
dashboard is part of the product. Which tools a role can use is configuration, so it belongs in
policies.

**API keys for the gateway instead of OAuth.** MCP defines an OAuth 2.1 flow, which needs an
authorization server. API keys plug into the same SDK hook (`TokenVerifier`), so OAuth can be added
without changing the pipeline. Clients that support only OAuth cannot connect until then.

**A tool server cannot steer the gateway.** Its schemas are input from another system. A schema that
cannot be evaluated blocks its tool, remote `$ref` URLs are never fetched, and duplicate tool names
are refused.

**No credential passthrough.** The gateway calls the tool server with its own secret, never the
agent's key. The sandbox accepts only that secret, so an agent cannot go around the gateway.

**A connection per operation.** Each call to the tool server opens its own MCP connection. This costs
a little time, but a dropped connection or a sleeping host affects one call rather than all agents.
Calls are never retried, because a lost answer does not prove the tool did not run.

**The sandbox ships in the backend image.** It is a separate program and process that shares no
code with the gateway, but one image and lockfile are simpler to build and deploy than two.

**The sandbox refuses ambiguous paths.** `/a/../b` and `//b` are errors, so each file has exactly one
name and a policy cannot be fooled by another spelling.

**Low-level MCP `Server`.** It passes downstream tool schemas through exactly, where the
decorator API would derive new ones from Python functions.

**Tests use real PostgreSQL.** Row locks and constraints are part of the security model, and
SQLite behaves differently.

## Database

| Table | Purpose |
| --- | --- |
| `users` | People, with a role. Deactivated, never deleted, so history stays attributable. |
| `user_sessions` | Dashboard logins: token hash and expiry. |
| `api_keys` | Agent credentials: hash, display prefix, expiry, revocation, last use. |

Planned: `policies` (M3), `approval_requests` (M4), `audit_events` (M5).

## Repository structure

```text
backend/
  src/sentinel/
    main.py          builds the FastAPI app
    config.py        settings from environment variables
    bootstrap.py     creates the first administrator
    api/             HTTP routes, schemas, dependencies
    auth/            credentials, permissions, throttling
    db/              models and engine
    gateway/         MCP endpoint, argument checks, tool server client
    policy/          (M3) policy engine, no I/O
    approvals/       (M4)
    audit/           (M5)
  src/sentinel_sandbox/  virtual-filesystem MCP server, its own process
  migrations/        Alembic
  tests/
examples/            an agent that connects through the gateway
frontend/            (M6) React dashboard
docs/
```
