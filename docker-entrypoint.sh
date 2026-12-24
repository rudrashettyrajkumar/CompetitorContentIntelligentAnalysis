#!/bin/sh
set -e

# Platforms mount volumes owned by root, so start as root, hand the volume to the app user,
# then drop privileges for good. Seeding and the server never run as root.
if [ "$(id -u)" = "0" ]; then
  mkdir -p /data
  chown -R app:app /data
  export HOME=/home/app
  exec setpriv --reuid=app --regid=app --init-groups "$0" "$@"
fi

# Seed demo data (fake LLM, no quota) so a new deployment has something to show.
# app.demo decides whether the database is empty; it only adds rows and never drops a
# table. If seeding fails, the server still starts. SEED_DEMO=false disables it.
if [ "${SEED_DEMO:-true}" = "true" ]; then
  python -m app.demo --if-empty || echo "[entrypoint] demo seeding failed, starting without it"
fi

exec "$@"
