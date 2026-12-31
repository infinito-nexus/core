#!/bin/sh
# Exception: stands in for cp, so a test can end the copy of a release right after matomo.php and core/Version.php arrived.
# Param: STUB_CP path of the real cp.
# Param: STUB_RELEASE_DIR release tree the image ships.
# Param: STUB_VOLUME_DIR data volume the release is copied into.
# Param: STUB_COPIES_LOG file that gets one line per started copy of the release, whose first call brings matomo.php.
# Param: STUB_COPY_FAILURE "none", "error" for a copy that fails half way, or "killed" for a container killed half way.
set -eu

case "$*" in
*/matomo.php*) echo copy >>"${STUB_COPIES_LOG}" ;;
esac
if [ "${STUB_COPY_FAILURE}" = none ]; then
	exec "${STUB_CP}" "$@"
fi
(cd "${STUB_RELEASE_DIR}" && "${STUB_CP}" --parents matomo.php core/Version.php "${STUB_VOLUME_DIR}")
if [ "${STUB_COPY_FAILURE}" = killed ]; then
	kill -9 0
fi
exit 1
