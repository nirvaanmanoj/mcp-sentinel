#!/bin/sh
# Container entry point: update the schema, ensure an administrator exists, then serve.
set -eu
alembic upgrade head
python -m sentinel.bootstrap
# The host's proxy terminates TLS. Trusting its headers gives redirects the right scheme;
# nothing in the application relies on the client address, which could be forged.
exec uvicorn --factory sentinel.main:create_app --host 0.0.0.0 --port "$PORT" \
  --no-access-log --proxy-headers --forwarded-allow-ips '*'
