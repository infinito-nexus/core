#!/usr/bin/env bash
# shellcheck shell=bash
# Environment:
#   ACCESS_DOMAIN          the canonical domain of the admin UI vhost
#   ACCESS_MESH_SOURCE     the node's own mesh address, empty off the mesh
#   ACCESS_DOCKER_SOURCE   the node's docker0 address, inside source docker
#   ACCESS_OUTSIDE_SOURCE  a TEST-NET address no class but public holds
#   ACCESS_ONION_DOMAIN    the onion sibling of ACCESS_DOMAIN, empty without svc-net-tor
#   ACCESS_TOR_SOCKS       the node's Tor SOCKS proxy, empty without svc-net-tor
#   ACCESS_SWARM           true|false

set -uo pipefail

: "${ACCESS_DOMAIN:?pass ACCESS_DOMAIN as env (from web-app-litellm test.env)}"
: "${ACCESS_DOCKER_SOURCE:?pass ACCESS_DOCKER_SOURCE as env (from web-app-litellm test.env)}"
: "${ACCESS_OUTSIDE_SOURCE:?pass ACCESS_OUTSIDE_SOURCE as env (from web-app-litellm test.env)}"
: "${ACCESS_SWARM:?pass ACCESS_SWARM as env (from web-app-litellm test.env)}"
ACCESS_MESH_SOURCE="${ACCESS_MESH_SOURCE:-}"
ACCESS_ONION_DOMAIN="${ACCESS_ONION_DOMAIN:-}"
ACCESS_TOR_SOCKS="${ACCESS_TOR_SOCKS:-}"
API_PATH="/v1/models"
UI_PATH="/ui/"
REFUSAL_MARKER="data-access-refused"

added=()
cleanup() {
	local address
	for address in "${added[@]}"; do
		ip address del "${address}/32" dev lo 2>/dev/null
	done
}
trap cleanup EXIT

failed=0
fail() {
	echo "[FAIL] $*"
	failed=$((failed + 1))
}

bind_source() {
	local address="$1"
	if ip -o address show | grep -qF " ${address}/"; then
		return 0
	fi
	ip address add "${address}/32" dev lo || return 1
	added+=("${address}")
}

request() {
	local body headers status location refused=no
	body="$(mktemp)"
	headers="$(mktemp)"
	status="$(curl "$@" --silent --insecure --max-time 30 -o "${body}" -D "${headers}" -w '%{http_code}')" || status="000"
	location="$(sed -nE 's/^[Ll]ocation: *([^[:space:]]*).*/\1/p' "${headers}" | head -n1)"
	grep -qF "${REFUSAL_MARKER}" "${body}" && refused=yes
	rm -f "${body}" "${headers}"
	echo "${status} ${location:--} ${refused}"
}

from_source() {
	local source="$1" path="$2"
	request --interface "${source}" --resolve "${ACCESS_DOMAIN}:443:${source}" "https://${ACCESS_DOMAIN}${path}"
}

through_tor() {
	request --socks5-hostname "${ACCESS_TOR_SOCKS}" "http://${ACCESS_ONION_DOMAIN}$1"
}

expect_admitted() {
	local case="$1" status location refused
	read -r status location refused <<<"$2"
	echo "ACCESS ${case} ${status}"
	if [[ "${status}" == "403" || "${status}" == "000" || "${refused}" == "yes" ]]; then
		fail "${case}: expected an answer other than the refusal, got ${status}"
	fi
}

expect_refused() {
	local case="$1" status location refused
	read -r status location refused <<<"$2"
	echo "ACCESS ${case} ${status}"
	if [[ "${status}" != "403" || "${refused}" != "yes" || "${location}" != "-" ]]; then
		fail "${case}: expected 403 with the refusal page and no Location, got ${status} refused=${refused} location=${location}"
	fi
}

if [[ "${ACCESS_SWARM}" == "true" ]]; then
	echo "ACCESS address cases skipped (swarm masquerades host-local clients of host-mode ports)"
else
	bind_source "${ACCESS_OUTSIDE_SOURCE}" || fail "cannot add ${ACCESS_OUTSIDE_SOURCE}/32 to lo"
	if [[ -n "${ACCESS_MESH_SOURCE}" ]]; then
		expect_admitted mesh "$(from_source "${ACCESS_MESH_SOURCE}" "${API_PATH}")"
	else
		echo "ACCESS mesh skipped (node off the mesh)"
	fi
	expect_admitted docker "$(from_source "${ACCESS_DOCKER_SOURCE}" "${API_PATH}")"
	expect_refused outside "$(from_source "${ACCESS_OUTSIDE_SOURCE}" "${API_PATH}")"
	expect_admitted outside-ui "$(from_source "${ACCESS_OUTSIDE_SOURCE}" "${UI_PATH}")"
fi

if [[ -n "${ACCESS_ONION_DOMAIN}" && -n "${ACCESS_TOR_SOCKS}" ]]; then
	expect_refused tor "$(through_tor "${API_PATH}")"
	expect_admitted tor-ui "$(through_tor "${UI_PATH}")"
else
	echo "ACCESS tor skipped (no svc-net-tor)"
fi

[[ "${failed}" -eq 0 ]]
