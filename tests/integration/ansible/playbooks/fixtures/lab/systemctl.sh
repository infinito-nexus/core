#!/bin/sh
# Env: STAND_IN_STATE STAND_IN_BACKUP
[ "${STAND_IN_BACKUP}" = fails ] && exit 1
generation="${STAND_IN_STATE}/backups/machine/repository/20270101010000"
mkdir -p "${generation}"
cp "${STAND_IN_STATE}/marker" "${generation}/marker"
[ "${STAND_IN_BACKUP}" = unfinished ] || echo '{}' >"${generation}/manifest.json"
