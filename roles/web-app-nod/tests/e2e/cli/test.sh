#!/usr/bin/env bash
# CLI test for web-app-nod: the browser and the workspace reach nothing private,
# the small Docker proxy knows two containers only, no container of the agent
# holds the Docker socket, and the access token stands in no log or command line.
#
# Env (rendered into test.env from templates/test.env.j2):
#   DATABASE_HOST, DATABASE_PORT     database as the Nod server reaches it
#   GATEWAY_ENABLED                  whether Nod uses the model gateway in this round
#   GATEWAY_URL                      model gateway as the Nod server reaches it
#   HOST_ADDRESSES                   public IPv4 addresses of the host, comma-separated
#   NOD_CONTAINER                    addressable Nod server
#   NOD_BROWSER_CONTAINER            browser of the agent
#   NOD_BROWSER_NETWORK_CONTAINER    firewall in front of the browser
#   NOD_RUNTIME_CONTAINER            small Docker proxy
#   NOD_TOKEN                        access token of Nod
#   NOD_WORKSPACE_CONTAINER          workspace of the agent
#   NOD_WORKSPACE_NETWORK_CONTAINER  firewall in front of the workspace
#   PROXY_CONTAINER                  front proxy, which adds the token behind the gate
set -euo pipefail

: "${DATABASE_HOST:?}"
: "${DATABASE_PORT:?}"
: "${GATEWAY_ENABLED:?}"
: "${GATEWAY_URL:?}"
: "${HOST_ADDRESSES:?}"
: "${NOD_CONTAINER:?}"
: "${NOD_BROWSER_CONTAINER:?}"
: "${NOD_BROWSER_NETWORK_CONTAINER:?}"
: "${NOD_RUNTIME_CONTAINER:?}"
: "${NOD_TOKEN:?}"
: "${NOD_WORKSPACE_CONTAINER:?}"
: "${NOD_WORKSPACE_NETWORK_CONTAINER:?}"
: "${PROXY_CONTAINER:?}"

HTTPS_PORT=443
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() {
	echo "[FAIL] $*" >&2
	exit 1
}

connect() {
	# nocheck: container-exec-resolver  address resolved by the caller and passed in
	container exec -i "$1" node - "$2" "$3" <"${here}/connect.js"
}

address_of() {
	# nocheck: container-exec-resolver  address resolved by the caller and passed in
	container exec "${NOD_CONTAINER}" getent ahostsv4 "$1" | awk 'NR == 1 { print $1 }'
}

gateways_of() {
	container inspect --type container \
		-f '{{range .NetworkSettings.Networks}}{{if .Gateway}}{{println .Gateway}}{{end}}{{end}}' "$1" | awk '/^[0-9.]+$/'
}

refuses_both() {
	local label="$1" host="$2" port="$3" guarded answer
	for guarded in "${NOD_BROWSER_CONTAINER}" "${NOD_WORKSPACE_CONTAINER}"; do
		answer="$(connect "${guarded}" "${host}" "${port}")"
		[[ "${answer}" == "closed" ]] || fail "${guarded} reaches ${label} on port ${port} (${answer})"
	done
	echo "[OK]   browser and workspace do not reach ${label}"
}

private_service() {
	local label="$1" host="$2" port="$3" address
	[[ "$(connect "${NOD_CONTAINER}" "${host}" "${port}")" == "open" ]] ||
		fail "the server itself does not reach ${label} at ${host}:${port}, so a refusal elsewhere proves nothing"
	address="$(address_of "${host}")"
	[[ -n "${address}" ]] || fail "the server does not resolve ${host}"
	refuses_both "${label} by name" "${host}" "${port}"
	refuses_both "${label} by address" "${address}" "${port}"
}

private_service "the database" "${DATABASE_HOST}" "${DATABASE_PORT}"

if [[ "${GATEWAY_ENABLED}" == "true" ]]; then
	authority="${GATEWAY_URL#*://}"
	authority="${authority%%/*}"
	private_service "the model gateway" "${authority%:*}" "${authority##*:}"
fi

host_addresses="$(
	gateways_of "${NOD_CONTAINER}"
	gateways_of "${NOD_BROWSER_NETWORK_CONTAINER}"
	gateways_of "${NOD_WORKSPACE_NETWORK_CONTAINER}"
)"
[[ -n "${host_addresses}" ]] || fail "no network of Nod names a gateway, so the host cannot be probed"
while read -r address; do
	timeout 10 bash -c "</dev/tcp/${address}/${HTTPS_PORT}" ||
		fail "the front proxy does not answer at ${address}:${HTTPS_PORT}, so a refusal elsewhere proves nothing"
	refuses_both "the host and its other apps" "${address}" "${HTTPS_PORT}"
done <<<"${host_addresses}"
for address in ${HOST_ADDRESSES//,/ }; do
	if [[ "${address}" == 127.* ]]; then
		echo "[SKIP] ${address} is the loopback of every container, so it proves nothing about the host"
		continue
	fi
	refuses_both "the public address of the host" "${address}" "${HTTPS_PORT}"
done

# nocheck: container-exec-resolver  address resolved by the caller and passed in
container exec -i "${NOD_CONTAINER}" node - \
	"${NOD_WORKSPACE_CONTAINER}" "${NOD_BROWSER_CONTAINER}" "${NOD_CONTAINER}" "${NOD_RUNTIME_CONTAINER}" \
	"${PROXY_CONTAINER}" <"${here}/runtime.js" ||
	fail "the small Docker proxy does not keep its limits"
echo "[OK]   the small Docker proxy knows the browser and the workspace only"

for name in "${NOD_CONTAINER}" "${NOD_BROWSER_CONTAINER}" "${NOD_WORKSPACE_CONTAINER}" \
	"${NOD_BROWSER_NETWORK_CONTAINER}" "${NOD_WORKSPACE_NETWORK_CONTAINER}"; do
	mounts="$(container inspect --type container -f '{{range .Mounts}}{{println .Source}}{{end}}' "${name}")"
	[[ "${mounts}" != *docker.sock* ]] || fail "${name} holds the Docker socket"
done
echo "[OK]   only the small Docker proxy holds the Docker socket"

bash "${here}/workflow/run.sh" || fail "Nod does not build and run a workflow in n8n"

for name in "${NOD_CONTAINER}" "${NOD_RUNTIME_CONTAINER}" "${NOD_BROWSER_CONTAINER}" "${PROXY_CONTAINER}"; do
	if container logs "${name}" 2>&1 | grep -F -f <(printf '%s\n' "${NOD_TOKEN}") >/dev/null; then
		fail "the log of ${name} holds the access token"
	fi
done
if grep -qsaF -f <(printf '%s\n' "${NOD_TOKEN}") /proc/[0-9]*/cmdline; then
	fail "a command line on the host holds the access token"
fi
echo "[OK]   the access token stands in no log and in no command line"

echo "ALL CHECKS PASSED"
