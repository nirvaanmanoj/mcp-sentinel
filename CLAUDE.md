# Instructions for Claude Code

MCP Sentinel is a security gateway between AI agents and MCP tools. It is a real, deployed
product and a portfolio project; the owner is a CS student learning as we build.

## Every session

1. Read `PROJECT_CONTEXT.md` first. It is the primary summary of the current state.
2. Check `git log --oneline -15` and `git fetch` before assuming what is or is not done. If the
   log and the context file disagree, trust the code and fix the file.
3. Never repeat completed work without a reason.
4. Update `PROJECT_CONTEXT.md` after each milestone or significant change, and before ending a
   session. Keep it concise; design rationale goes in `docs/ARCHITECTURE.md`.

## Rules that do not bend

- Security decisions are deterministic. No LLM ever decides, or influences, allow or deny.
- Fail closed: an error, a missing policy or an unknown tool means the call is not forwarded.
- Agent API keys never authenticate to the management API, and dashboard sessions never
  authenticate to the gateway. This is what stops an agent approving its own requests.
- Store credentials only as hashes. Never log, echo or commit secrets.
- The sandbox never touches the host filesystem.

## Conventions

- Follow the structure in `docs/ARCHITECTURE.md`. `api/` handles HTTP only; logic lives in
  domain packages such as `auth/`.
- Full type hints, `mypy --strict`, `ruff`. Comments explain why, not what.
- Schema changes need an Alembic migration; a test fails if models and migrations differ.
- Every security rule needs a negative test. For important ones, remove the check and confirm
  that a test fails.
- Read the official docs for the installed MCP SDK version before writing protocol code. v2
  differs greatly from v1, and most examples online are v1.
- No placeholder features. Do not claim something works unless it was run.

## Git

- Run the checks in `PROJECT_CONTEXT.md` before committing. Commit each meaningful step with a
  conventional message (`feat:`, `fix:`, `test:`, `docs:`, `deploy:`) and push.
- Keep `main` working. Never force-push or rewrite pushed history without permission.

## Ask the owner first

Paid or new external services, destructive operations, changes to the technology stack, and
anything needing their accounts. Explain significant decisions in plain language.
