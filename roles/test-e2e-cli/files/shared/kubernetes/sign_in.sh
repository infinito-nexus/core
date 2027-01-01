# shellcheck shell=bash
# Param: prepare, forget       functions of the command test that make and remove the login and the database of the
#                              consumer; both may use `apply`, `owned` and `limit`
# Param: SIGN_IN_IS_STACK_HOST true on the one host that asks the cluster
# Param: SIGN_IN_ENGINE        namespace of the engine
# Param: SIGN_IN_NAME          name of the consumer, its namespace, its login and its database
# Param: SIGN_IN_SECONDS       how long each step may take
# Param: SIGN_IN_CLIENT_B64    the objects of the client
# Param: SIGN_IN_ANSWER        what a client says that reached the writer with its own login

: "${SIGN_IN_IS_STACK_HOST:?}" "${SIGN_IN_ENGINE:?}" "${SIGN_IN_NAME:?}" "${SIGN_IN_SECONDS:?}"
: "${SIGN_IN_CLIENT_B64:?}" "${SIGN_IN_ANSWER:?}"

if [ "${SIGN_IN_IS_STACK_HOST}" != "true" ]; then
	echo "[SKIP] the stack host signs in as a consumer"
	exit 0
fi

owned=(--namespace="${SIGN_IN_ENGINE}" --selector="infinito.nexus/part=${SIGN_IN_NAME}")
limit="--timeout=${SIGN_IN_SECONDS}s"

apply() {
	printf '%s' "$1" | base64 -d | kubectl apply --server-side --filename=- >&2
}

remove() {
	kubectl delete namespace "${SIGN_IN_NAME}" --ignore-not-found "${limit}" >&2
	forget
	kubectl delete networkpolicies "${owned[@]}" "${limit}" >&2
}

remove
trap remove EXIT

prepare
apply "${SIGN_IN_CLIENT_B64}"

client=(--namespace="${SIGN_IN_NAME}" job/client)
if ! kubectl wait "${client[@]}" --for=condition=Complete "${limit}" >&2; then
	echo "[FAIL] a consumer could not sign in through the Service of the writer" >&2
	kubectl logs "${client[@]}" >&2
	exit 1
fi
said="$(kubectl logs "${client[@]}")"
if [ "${said}" != "${SIGN_IN_ANSWER}" ]; then
	echo "[FAIL] the Service led ${SIGN_IN_NAME} to: ${said}" >&2
	exit 1
fi
echo "[OK]   a consumer signed in through the Service of the writer and wrote"
