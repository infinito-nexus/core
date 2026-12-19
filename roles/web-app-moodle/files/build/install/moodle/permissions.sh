#!/bin/bash
set -euxo pipefail

: "${MOODLE_CODE_DIR:?required}"
: "${MOODLE_DATA_DIR:?required}"
: "${MOODLE_RUNTIME_USER:?required}"

find "${MOODLE_CODE_DIR}" \( ! -user root -o ! -group root \) -exec chown -h root:root {} +
find "${MOODLE_CODE_DIR}" -type d ! -perm 0755 -exec chmod 0755 {} +
find "${MOODLE_CODE_DIR}" -type f ! -perm 0644 -exec chmod 0644 {} +
chown "root:${MOODLE_RUNTIME_USER}" "${MOODLE_CODE_DIR}/config.php"
chmod 0640 "${MOODLE_CODE_DIR}/config.php"

mkdir -p "${MOODLE_DATA_DIR}"
chown "${MOODLE_RUNTIME_USER}:${MOODLE_RUNTIME_USER}" "${MOODLE_DATA_DIR}"
