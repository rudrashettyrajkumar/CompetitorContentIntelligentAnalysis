#!/bin/sh
set -e

# Seed demo data (fake LLM, no quota) so a new deployment has something to show.
# app.demo decides whether the database is empty; it only adds rows and never drops a
# table. If seeding fails, the server still starts. SEED_DEMO=false disables it.
if [ "${SEED_DEMO:-true}" = "true" ]; then
  python -m app.demo --if-empty || echo "[entrypoint] demo seeding failed, starting without it"
fi

exec "$@"
