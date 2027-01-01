#!/usr/bin/env bash
# Param: SIGN_IN_ADMIN_CALL  the command that asks the writer as the administrator, its words split by commas
# Param: SIGN_IN_CREATE_B64  the SQL that makes the login and the database
# Param: SIGN_IN_DROP_B64    the SQL that removes both
# Param: SIGN_IN_*           see shared/kubernetes/sign_in.sh
set -euo pipefail

: "${SIGN_IN_ADMIN_CALL:?}" "${SIGN_IN_CREATE_B64:?}" "${SIGN_IN_DROP_B64:?}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IFS=, read -ra admin_call <<<"${SIGN_IN_ADMIN_CALL}"

ask() {
	printf '%s' "$1" | base64 -d | "${admin_call[@]}" >&2
}

prepare() {
	ask "${SIGN_IN_CREATE_B64}"
}

forget() {
	ask "${SIGN_IN_DROP_B64}"
}

# shellcheck source=roles/test-e2e-cli/files/shared/kubernetes/sign_in.sh
. "${here}/../shared/kubernetes/sign_in.sh"
