#!/usr/bin/env bash
# Param: SIGN_IN_IS_STACK_HOST - true on the one host that asks the cluster
# Param: SIGN_IN_ENGINE - namespace of the engine
# Param: SIGN_IN_NAME - name of the consumer, its namespace, its login and its database
# Param: SIGN_IN_SECONDS - how long each step may take
# Param: SIGN_IN_LOGIN_B64 - the objects of the login
# Param: SIGN_IN_DATABASE_B64 - the object of the database
# Param: SIGN_IN_CLIENT_B64 - the objects of the client
set -euo pipefail

: "${SIGN_IN_IS_STACK_HOST:?}" "${SIGN_IN_ENGINE:?}" "${SIGN_IN_NAME:?}" "${SIGN_IN_SECONDS:?}"
: "${SIGN_IN_LOGIN_B64:?}" "${SIGN_IN_DATABASE_B64:?}" "${SIGN_IN_CLIENT_B64:?}"

if [ "${SIGN_IN_IS_STACK_HOST}" != "true" ]; then
	echo "[SKIP] the stack host signs in as a consumer"
	exit 0
fi

databases=databases.postgresql.cnpg.io
logins=databaseroles.postgresql.cnpg.io
owned=(--namespace="${SIGN_IN_ENGINE}" --selector="infinito.nexus/part=${SIGN_IN_NAME}")
limit="--timeout=${SIGN_IN_SECONDS}s"

remove() {
	kubectl delete namespace "${SIGN_IN_NAME}" --ignore-not-found "${limit}" >&2
	kubectl delete "${databases}" "${owned[@]}" "${limit}" >&2
	kubectl delete "${logins}" "${owned[@]}" "${limit}" >&2
	kubectl delete secrets,networkpolicies "${owned[@]}" "${limit}" >&2
}

apply() {
	printf '%s' "$1" | base64 -d | kubectl apply --server-side --filename=- >&2
}

await() {
	kubectl wait "$1" "${owned[@]}" "--for=jsonpath={.status.applied}=true" "${limit}" >&2
}

remove
trap remove EXIT

apply "${SIGN_IN_LOGIN_B64}"
await "${logins}"
apply "${SIGN_IN_DATABASE_B64}"
await "${databases}"
apply "${SIGN_IN_CLIENT_B64}"

client=(--namespace="${SIGN_IN_NAME}" job/client)
if ! kubectl wait "${client[@]}" --for=condition=Complete "${limit}" >&2; then
	echo "[FAIL] a consumer could not sign in through the Service of the writer" >&2
	kubectl logs "${client[@]}" >&2
	exit 1
fi
said="$(kubectl logs "${client[@]}")"
if [ "${said}" != "${SIGN_IN_NAME}|f" ]; then
	echo "[FAIL] the Service led ${SIGN_IN_NAME} to: ${said}" >&2
	exit 1
fi
echo "[OK]   a consumer signed in through the Service of the writer and wrote"
