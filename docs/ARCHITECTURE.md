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

1. **Authenticate.** API key → user → role. Failure: HTTP 401.
2. **Identify the tool.** Unknown tools are denied.
3. **Normalise.** Fill in the schema's defaults and make paths canonical, so `/public/../secret` is
   judged as `/secret`. The normalised call is also what gets forwarded.
4. **Validate arguments** against the tool's JSON Schema. The MCP SDK v2 advertises schemas but
   does not enforce them, so the gateway does. Arguments the schema does not declare are refused.
5. **Evaluate policy** to get ALLOW, DENY or REQUIRE_APPROVAL, with a reason.
6. **Write the audit event.** If this fails, the call is not forwarded.
7. **Act.** Forward, refuse, or create a pending approval.
8. **Record the outcome** and duration.

### Policy evaluation

A policy has an effect, an explanation, and the calls it applies to: roles, tool names, path patterns
and argument conditions. All of these must match.

- **The strictest effect wins: DENY, then REQUIRE_APPROVAL, then ALLOW.** Policies have no order or
  priority, so adding an ALLOW can never cancel a DENY.
- **No match means DENY.**
- **Each path is judged on its own** and the strictest result stands. Permission for one path never
  carries another along.
- **What is judged is what runs.** Schema defaults are filled in and paths made canonical first, and
  that exact version is forwarded. Listing files without naming a directory is judged as listing `/`.
- **A policy that cannot be read blocks every call.** Skipping it could silently remove a DENY.

In path patterns `*` matches within one segment and `**` matches any number of segments, so
`/public/**` covers `/public` and everything below it. Matching is case-sensitive.

The engine is a pure function: policies and a request in, a decision out. It uses no database, clock
or network, so it can be tested exhaustively. `POST /api/v1/policies/test` runs the same code to show
what would happen to a call without running it.

Limit: policies see only the paths in the arguments named by `PATH_ARGUMENTS`. If a tool takes paths
under another name, add that name before connecting it.

### Approvals

Waiting for a person can outlast any HTTP request, so the agent is answered at once: not run yet,
and here is a request ID. When an administrator approves, the *gateway* runs the call it stored. The
agent never sends it again, so it cannot swap the arguments after approval. It follows up with the
gateway's own tool, `sentinel_check_approval`, which shows an agent only its own requests.

```mermaid
stateDiagram-v2
    [*] --> pending: policy requires approval
    pending --> rejected: administrator rejects
    pending --> expired: nobody decides in time
    pending --> blocked: approved, but no longer permitted
    pending --> executing: approved and claimed
    executing --> succeeded
    executing --> tool_error: tool reported a failure
    executing --> unknown: no usable answer
```

- **At most one run.** Approving claims the request with one conditional `UPDATE` that requires it to
  be pending and unexpired. That commits before the tool is called, so neither a double click nor a
  crash can run it twice. The price is honesty about doubt: an interrupted call ends as `unknown`.
- **Approval does not override later restrictions.** The key, account, role and policies are checked
  again first. The call must also still normalise to exactly the arguments the approver saw.
- **Expiry is worked out on reading**, not by a background job that could stop and leave old requests
  open.
- **The queue cannot be flooded.** Repeating a waiting call returns the same request, and each key may
  have 20 waiting.

Administrators may approve calls made with their own keys. A rule that requires a second person would
suit larger teams, but would lock out an installation with one administrator.

### Audit log

- **No record, no call.** The event is committed before anything is forwarded. If that fails, so does
  the call. Approvals and administrative changes commit together with their event.
- **Append-only.** Database triggers refuse `UPDATE`, `DELETE` and `TRUNCATE`. A call's outcome is
  therefore a second row in `audit_outcomes`. If it goes missing, the event shows `unknown`.
- **Redaction keeps what is known to be safe** rather than hunting for secrets: paths, numbers and
  flags stay, other values become a description such as `[text, 27 characters]`. Validation messages
  never quote values, and database errors never include them in the application log.
- **Events copy names instead of linking to them**, so renaming or deleting something does not alter
  its history.

Limit: the application's database role also runs the migrations, so it owns these tables. Ordinary
statements are refused, but someone holding the database password could remove the triggers first.
Running the application as a second role that does not own the tables would close this.

### Dashboard

A static React application that uses only the public API. It hides what a role cannot do, but the API
decides. Its types are generated from the API description in `frontend/openapi.json`, and tests fail
when either side changes alone.

What an agent sends is shown to the person who decides, so the dashboard treats it as hostile:

- **Exact text.** Approvals show the arguments as text made by the server. Browsers round large numbers
  when they parse JSON, so the approver could otherwise see a different number from the one used.
- **Nothing hidden.** Invisible characters, and those that reverse the direction of text, appear as
  highlighted codes. Long arguments say how long they are.
- **Confirmation shows the call again.** The list refreshes by itself, so a button could move just
  before a click.

Limit: letters from different alphabets that look alike are not pointed out.

## Testing

| Layer | Runs against | Shows |
| --- | --- | --- |
| `backend/tests` | The application in memory, a real PostgreSQL | Every rule, including races and failures |
| `frontend/tests` | The dashboard in a simulated browser, a stand-in API | What people see, and when nothing may be sent |
| `e2e/tests` | The built containers and dashboard | The demo scenarios, with a real agent and a real browser |

The end-to-end agent is the official TypeScript MCP client, while the gateway uses the Python one, so
the tests also show that independent implementations work together. They fail on any browser error,
including anything the Content Security Policy blocks. They create their own users, keys, files and
policies, so they can run against a deployed site too.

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
is that an XSS bug could read the token, so sessions are short, the token stays in one
tab's `sessionStorage`, and the built dashboard has a Content Security Policy that runs only its own
code and connects only to the API.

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
| `policies` | Rules for tool calls. A starting set is inserted once, by the migration. |
| `approval_requests` | Held calls: arguments, status, who decided, result. |
| `audit_events` | What happened, who did it, the decision and why. Append-only. |
| `audit_outcomes` | How a forwarded call ended and how long it took. Append-only. |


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
    policy/          policy engine (pure) and its database loader
    approvals/       held calls and their state changes
    audit/           redaction, recording and searching events
  src/sentinel_sandbox/  virtual-filesystem MCP server, its own process
  migrations/        Alembic
  tests/
e2e/                 end-to-end tests, run.sh starts everything they need
examples/            an agent that connects through the gateway
frontend/
  openapi.json       API description, written by backend/scripts/export_openapi.py
  src/api/           typed client and login token
  src/components/    shared parts of pages
  src/pages/         one file per page
  tests/
docs/
```
