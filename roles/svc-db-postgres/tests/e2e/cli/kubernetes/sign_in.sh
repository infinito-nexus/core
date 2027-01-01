#!/usr/bin/env bash
# shellcheck disable=SC2154
# Param: SIGN_IN_LOGIN_B64 - the objects of the login
# Param: SIGN_IN_DATABASE_B64 - the object of the database
# Param: SIGN_IN_* - see shared/kubernetes/sign_in.sh
set -euo pipefail

: "${SIGN_IN_LOGIN_B64:?}" "${SIGN_IN_DATABASE_B64:?}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
databases=databases.postgresql.cnpg.io
logins=databaseroles.postgresql.cnpg.io

await() {
	kubectl wait "$1" "${owned[@]}" "--for=jsonpath={.status.applied}=true" "${limit}" >&2
}

prepare() {
	apply "${SIGN_IN_LOGIN_B64}"
	await "${logins}"
	apply "${SIGN_IN_DATABASE_B64}"
	await "${databases}"
}

forget() {
	kubectl delete "${databases}" "${owned[@]}" "${limit}" >&2
	kubectl delete "${logins}" "${owned[@]}" "${limit}" >&2
	kubectl delete secrets "${owned[@]}" "${limit}" >&2
}

# shellcheck source=roles/test-e2e-cli/files/shared/kubernetes/sign_in.sh
. "${here}/../shared/kubernetes/sign_in.sh"
