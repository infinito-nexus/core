#!/bin/bash
set -euo pipefail

: "${MOODLE_DATA_DIR:?required}"
: "${MOODLE_LOCAL_CACHE_DIR:?required}"
: "${MOODLE_RUNTIME_USER:?required}"

mkdir -p "${MOODLE_DATA_DIR}"
find "${MOODLE_DATA_DIR}" \( ! -user "${MOODLE_RUNTIME_USER}" -o ! -group "${MOODLE_RUNTIME_USER}" \) -exec chown -h "${MOODLE_RUNTIME_USER}:${MOODLE_RUNTIME_USER}" {} + || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

mkdir -p "${MOODLE_LOCAL_CACHE_DIR}"
if [ "$(id -u)" -eq 0 ]; then
  chown -R "${MOODLE_RUNTIME_USER}:${MOODLE_RUNTIME_USER}" "${MOODLE_LOCAL_CACHE_DIR}"
fi

if [ "$(id -u)" -eq 0 ] && [ "${1:-}" != "php-fpm" ]; then
  exec gosu "${MOODLE_RUNTIME_USER}" "$@"
fi
exec "$@"
