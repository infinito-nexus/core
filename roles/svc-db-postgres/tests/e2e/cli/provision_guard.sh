#!/usr/bin/env bash
# shellcheck shell=bash
# Env:
#   DB_CONTAINER       database container
#   DB_OS_USER         system user of the server inside the container
#   PROVISION_SQL_B64  base64 of files/sql/provision.sql
set -euo pipefail

HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export DB_NAME=e2e_provision_guard DB_USER=e2e_provision_guard DB_EXTENSIONS=
DB_PASSWORD="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
export DB_PASSWORD

admin() {
	container exec -i --user "${DB_OS_USER}" \
		-e DB_NAME -e DB_USER -e DB_PASSWORD -e DB_EXTENSIONS \
		"${DB_CONTAINER}" psql -v ON_ERROR_STOP=1 -U postgres -Atq "$@"
}

provision() {
	base64 -d <<<"${PROVISION_SQL_B64}" | admin -d postgres
}

cleanup() {
	admin -d postgres -c "DROP DATABASE IF EXISTS ${DB_NAME}" -c "DROP ROLE IF EXISTS ${DB_USER}"
}

cleanup
trap cleanup EXIT
provision
admin -d "${DB_NAME}" <"${HERE}/foreign_format.sql"
DB_EXTENSIONS=pg_trgm
provision
[ "$(admin -d "${DB_NAME}" -c "SELECT count(*) FROM pg_extension WHERE extname = 'pg_trgm'")" = 1 ]
echo "[OK]   provisioning runs no function of the database it provisions"
