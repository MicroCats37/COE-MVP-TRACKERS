#!/bin/sh
set -eu

# Named volumes are mounted as root-owned paths. Prepare SQLite storage before
# dropping privileges so the API itself still runs as the unprivileged user.
sqlite_path="${SQLITE_PATH:-data/coe.sqlite3}"
case "$sqlite_path" in
    /*) sqlite_directory=$(dirname "$sqlite_path") ;;
    *) sqlite_directory="/app/$(dirname "$sqlite_path")" ;;
esac
mkdir -p "$sqlite_directory"
chown appuser:appuser "$sqlite_directory"

# SQLite schema creation happens in the FastAPI lifespan. Seed only when an
# operator explicitly asks for it; normal container restarts must not alter data.
if [ "${COE_SEED_ON_START:-false}" = "true" ]; then
    gosu appuser python -m app.adapters.sqlite.seed
fi

exec gosu appuser "$@"
