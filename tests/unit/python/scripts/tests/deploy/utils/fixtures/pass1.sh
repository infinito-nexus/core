#!/usr/bin/env bash
# Param: $1 path of migration.sh; runs its migration_pass1 against BASELINE_DIR
# Param: BASELINE_DIR checkout the stubbed migration_checkout hands back
# shellcheck source=/dev/null
. "$1"
migration_checkout() { printf '%s\n' "${BASELINE_DIR}"; }
migration_pass1 web-app-under-test true
