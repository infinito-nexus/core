#!/usr/bin/env bash
# Param: $1 path of migration.sh; runs its migration_pass2 against BASELINE_DIR
# Param: BASELINE_DIR checkout the stubbed migration_checkout hands back; the stubbed make writes the INFINITO_DOMAIN it sees to BASELINE_DIR/dotenv, the stubbed upgrade to BASELINE_DIR/upgrade
# shellcheck source=/dev/null
. "$1"
migration_checkout() { printf '%s\n' "${BASELINE_DIR}"; }
make() { printenv INFINITO_DOMAIN >"${BASELINE_DIR}/dotenv"; }
upgrade() { printenv INFINITO_DOMAIN >"${BASELINE_DIR}/upgrade"; }
migration_pass2 upgrade
