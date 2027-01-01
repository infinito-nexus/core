#!/usr/bin/env bash
# Param: $1 path of migration.sh; runs its migration_pass1 against BASELINE_DIR
# Param: BASELINE_DIR checkout whose planner serves the row on no such node
# shellcheck source=/dev/null
. "$1"
migration_checkout() { printf '%s\n' "${BASELINE_DIR}"; }
_migration_planner() { return 3; }
migration_pass1 web-app-under-test false
printf 'baseline left for pass 2: <%s>\n' "${INFINITO_MIGRATION_BASELINE:-}"
