#!/usr/bin/env bash
# Build the whole system, test it from the outside, and remove it again.
# Arguments go to Playwright, for example: ./run.sh scenarios
set -euo pipefail
cd "$(dirname "$0")"

E2E_ADMIN_EMAIL=admin@example.com
E2E_ADMIN_PASSWORD=$(node -p 'crypto.randomBytes(24).toString("base64url")')
E2E_API_URL=http://localhost:8100
E2E_DASHBOARD_URL=http://localhost:5183
E2E_COMPOSE="docker compose -f ../docker-compose.yml -f compose.yml"
export E2E_ADMIN_EMAIL E2E_ADMIN_PASSWORD E2E_API_URL E2E_DASHBOARD_URL E2E_COMPOSE

finish() {
  status=$?
  trap - EXIT
  if [ "$status" -ne 0 ]; then $E2E_COMPOSE logs --tail 50 api sandbox || true; fi
  $E2E_COMPOSE down --volumes >/dev/null 2>&1 || true
  exit "$status"
}
trap finish EXIT

# Set E2E_UP_FLAGS=--no-build to test images that were built before.
$E2E_COMPOSE up --detach --wait ${E2E_UP_FLAGS:---build}
VITE_API_URL=$E2E_API_URL npm --prefix ../frontend run build -- --outDir ../e2e/.dashboard --emptyOutDir
npx playwright test "$@"
