# Roadmap

A milestone is done when its acceptance criteria have been tested, its docs are updated and it is
committed.

| # | Milestone | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 0 | Foundation | Architecture, roadmap and context files exist | Done |
| 1 | Backend, database, auth | Login, roles, users and API keys work in containers; secrets only hashed; negative tests | Done |
| 2 | Sandbox and gateway | An SDK client lists and calls sandbox tools through `/mcp` with an API key; invalid arguments and keys refused; path escapes impossible | Done |
| 3 | Policy engine | ALLOW, DENY and REQUIRE_APPROVAL with reasons, from database policies; default deny; traversal tests; policy API | Done |
| 4 | Approvals | Nothing runs before approval; each approval runs once under concurrency; expiry; rejection | Done |
| 5 | Audit log | Every call leaves an event, including failures; redaction; the application's database role cannot update or delete events | Next |
| 6 | Dashboard | Overview, logs, policies, approvals and configuration, all on live data | |
| 7 | End-to-end tests | The five demo scenarios run in CI from a real MCP client | |
| 8 | Deployment | Public URLs pass the same scenarios; data survives a redeploy | |
| 9 | Polish | README with screenshots, demo script, integration guide | |

Two deliberate adjustments:

- From M2 to M4, each step logs its decisions. M5 turns this into the tamper-resistant audit store.
- A first deployment is worth doing before M8, to find hosting problems early. Now that policies
  are enforced, any point from here on is suitable.

## External services

| Service | For | Needed | Cost |
| --- | --- | --- | --- |
| GitHub | Code and CI | Now | Free |
| Neon | Hosted PostgreSQL | First deployment | Free tier |
| Render | Backend, sandbox, frontend | First deployment | Free tier; idle services sleep, so a first request can be slow |

Check current free-tier limits before deploying. Nothing paid is created without the owner's
approval.
