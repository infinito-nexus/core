#!/bin/sh
# Exception: stands in for /entrypoint.sh of the matomo image and keeps its guard, so a half copy that holds matomo.php counts as finished.
# Param: STUB_RELEASE_DIR release tree the image ships.
set -eu

if [ ! -e matomo.php ]; then
	cp -a "${STUB_RELEASE_DIR}/." .
fi

exec "$@"
