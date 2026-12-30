#!/usr/bin/env bash
set -euo pipefail

export PGCTLTIMEOUT=3600

# shellcheck source=/dev/null
source docker-entrypoint.sh
docker_setup_env

if [[ -n "$DATABASE_ALREADY_EXISTS" ]]; then
  docker_create_db_directories
  if [[ "$(id -u)" == 0 ]]; then
    exec gosu "$(stat -c %U "$PGDATA")" bash "$0"
  fi
  docker_temp_server_start postgres
  docker_process_sql -f "$(dirname "$0")/password.sql"
  docker_temp_server_stop
fi

exec docker-entrypoint.sh postgres
