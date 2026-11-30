#!/bin/sh
set -eu

# The context of the COE lives in PostgreSQL: the data belongs to the volume
# of the database and the API writes nothing to its own filesystem. There is
# no directory to prepare and no file to own before the process drops its
# privileges.

# The schema is created by the FastAPI lifespan. Seed only when an operator
# explicitly asks for it; normal container restarts must not alter data.
if [ "${COE_SEED_ON_START:-false}" = "true" ]; then
    gosu appuser python -m app.adapters.database.seed
fi

exec gosu appuser "$@"
