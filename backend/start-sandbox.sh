#!/bin/sh
# Runs the demonstration tool server instead of the gateway.
set -eu
exec uvicorn --factory sentinel_sandbox.server:create_app --host 0.0.0.0 --port "$PORT" \
  --no-access-log
