#!/bin/bash
set -euxo pipefail

: "${MOODLE_CODE_DIR:?required}"
: "${MOODLE_TARBALL_URL:?required}"
: "${MOODLE_VERSION_FILE:?required}"
: "${MOODLE_AUTH_SUBDIR:?required}"

TARBALL_PATH="$(mktemp -t moodle-tarball.XXXXXX)"
trap 'rm -rf "${TARBALL_PATH}"' EXIT

curl --connect-timeout 5 --max-time 600 --retry 3 --retry-all-errors --retry-delay 2 -fSL -o "${TARBALL_PATH}" "${MOODLE_TARBALL_URL}"
file "${TARBALL_PATH}"

rm -rf "${MOODLE_CODE_DIR}"
mkdir -p "${MOODLE_CODE_DIR}"
tar -xzf "${TARBALL_PATH}" --strip-components=1 -C "${MOODLE_CODE_DIR}"

test -d "${MOODLE_CODE_DIR}/${MOODLE_AUTH_SUBDIR}"
test -f "${MOODLE_CODE_DIR}/${MOODLE_VERSION_FILE}"

COMPOSER_ALLOW_SUPERUSER=1 composer install --no-dev --classmap-authoritative --no-interaction --working-dir="${MOODLE_CODE_DIR}"
