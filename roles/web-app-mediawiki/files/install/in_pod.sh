#!/usr/bin/env bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-mediawiki/tests/integration/python/test_pod.py
# Usage: in_pod.sh HTML_DIR DB_HOST DB_PORT DB_USER DB_NAME URL SITENAME ADMIN_NAME
# Env: MW_DB_PASSWORD of DB_USER; MW_ADMIN_PASSWORD of ADMIN_NAME when the database is empty.
set -euo pipefail

RUN="$1/maintenance/run.php"
DB_HOST="$2"
DB_PORT="$3"
DB_USER="$4"
DB_NAME="$5"
URL="$6"
SITENAME="$7"
ADMIN_NAME="$8"

held="$(php "$RUN" sql --query 'SELECT COUNT(*) AS held FROM information_schema.tables WHERE table_schema=DATABASE()' |
	sed -n 's/^ *\[held\] => //p')"

if [ "${held:?the database did not tell how many tables it holds}" -eq 0 ]; then
	echo "[mw] Fresh DB detected -> running install"
	scratch="$(mktemp -d)"
	trap 'rm -rf "$scratch"' EXIT
	printf '%s' "${MW_DB_PASSWORD:?arrived empty}" >"$scratch/database"
	printf '%s' "${MW_ADMIN_PASSWORD:?arrived empty}" >"$scratch/admin"
	MW_CONFIG_FILE="$scratch/LocalSettings.php" php "$RUN" install \
		--confpath "$scratch" \
		--dbtype mysql \
		--dbserver "$DB_HOST:$DB_PORT" \
		--dbname "$DB_NAME" \
		--dbuser "$DB_USER" \
		--dbpassfile "$scratch/database" \
		--passfile "$scratch/admin" \
		--server "$URL" \
		--scriptpath "" \
		"$SITENAME" \
		"$ADMIN_NAME"
fi

php "$RUN" update --quick
