#!/bin/bash
# Output: the database of the pod as SQL
set -euo pipefail

exec pg_dump --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}"
