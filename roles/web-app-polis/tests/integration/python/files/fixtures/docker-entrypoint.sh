#!/usr/bin/env bash
docker_setup_env() { export DATABASE_ALREADY_EXISTS="$FIXTURE_EXISTS"; }
docker_create_db_directories() { echo "directories"; }
docker_temp_server_start() { echo "socket server up"; }
docker_process_sql() {
  echo "statement $(basename "$2")"
  cat "$2" >/dev/null
  return "$FIXTURE_SQL"
}
docker_temp_server_stop() { echo "socket server down"; }
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  echo "server $*"
fi
