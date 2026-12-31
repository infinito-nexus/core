#!/usr/bin/env bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-akaunting/tests/integration/python/test_pod.py
# Args:
#   $1: marker file of a finished install, in the volume.
# Environment:
#   the settings of the container.
# Output:
#   INSTALLED after an install, PRESENT when the marker exists.
set -euo pipefail

marker="${1:?the marker file is missing}"
if [ -e "$marker" ]; then
	echo PRESENT
	exit 0
fi
php artisan install \
	--db-host="$DB_HOST" \
	--db-port="$DB_PORT" \
	--db-name="$DB_NAME" \
	--db-username="$DB_USERNAME" \
	--db-password="$DB_PASSWORD" \
	--db-prefix="$DB_PREFIX" \
	--company-name="$COMPANY_NAME" \
	--company-email="$COMPANY_EMAIL" \
	--admin-email="$ADMIN_EMAIL" \
	--admin-password="$ADMIN_PASSWORD" \
	--locale="$LOCALE" \
	--no-interaction
touch "$marker"
echo INSTALLED
