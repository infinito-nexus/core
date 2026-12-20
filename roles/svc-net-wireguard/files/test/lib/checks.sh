#!/usr/bin/env bash
# shellcheck shell=bash
#
# Expects from test.sh: BULK_BYTES, the probes from lib/probes.sh, and on()
# from lib/hosts.sh.

failures=0

check() {
	local description="$1"
	shift
	if "$@"; then
		echo "[PASS] ${description}"
	else
		echo "[FAIL] ${description}" >&2
		failures=$((failures + 1))
	fi
}

not() {
	! "$@"
}

expect_reach() {
	local from="$1" to="$2" mesh="$3" target
	target="$(address "${to}" "${mesh}")"
	if [[ -z "${target}" ]]; then
		check "${to} holds an address on ${mesh}" false
		return
	fi
	check "${from} pings ${to} at ${target} over ${mesh}" pings "${from}" "${target}"
	check "${from} opens SSH to ${target} over ${mesh} and lands on ${to}" lands_on "${from}" "${target}" "${to}"
	check "${from} pulls ${BULK_BYTES} bytes from ${to} over ${mesh} intact" carries_bulk "${from}" "${to}" "${target}"
}

expect_roaming() {
	local hub="$1" roamer="$2" mesh="$3" port="$4" hub_ipv4
	hub_ipv4="$(underlay_ipv4 "${roamer}" "${hub}")"
	check "${hub} listens on ${mesh} port ${port}" conf_has "${hub}" "${mesh}" "^ListenPort = ${port}$"
	check "${hub} dials no spoke on ${mesh}" not conf_has "${hub}" "${mesh}" '^Endpoint'
	check "${roamer} dials ${hub} at its IPv4 address ${hub_ipv4} on ${mesh}" conf_has "${roamer}" "${mesh}" "^Endpoint = ${hub_ipv4//./\\.}:${port}$"
	check "${roamer} keeps its path to ${hub} open" conf_has "${roamer}" "${mesh}" '^PersistentKeepalive = 25$'
	check "${roamer} does not listen on ${mesh}" not conf_has "${roamer}" "${mesh}" '^ListenPort'
}

expect_dual_stack() {
	local from="$1" name="$2"
	check "${name} resolves to an IPv4 and an IPv6 address on ${from}" dual_stack "${from}" "${name}"
}

expect_sized() {
	local host="$1" mesh="$2" header="$3"
	check "${host} sizes ${mesh} for the ${header}-byte tunnel header" mtu_leaves "${host}" "${mesh}" "${header}"
}

expect_refused() {
	local description="$1" pattern="$2" host="$3" mesh="$4" conf
	shift 4
	conf="$(conf_path "${mesh}")"
	check "${host} holds a rendered ${mesh} before the refused deploy" on "${host}" mv "${conf}" "${conf}.held"
	check "${description}" deploy_fails_with "${pattern}" "${host}" "$@"
	check "the refused deploy rendered no ${mesh} on ${host}" not on "${host}" test -e "${conf}"
	if on "${host}" test -e "${conf}.held"; then
		on "${host}" mv -f "${conf}.held" "${conf}"
	fi
}

expect_ipv4_hub() {
	local hub="$1" spoke="$2" mesh="$3" port="$4" address="$5"
	check "${spoke} dials ${hub} at ${address}:${port} on ${mesh}" conf_has "${spoke}" "${mesh}" "^Endpoint = ${address//./\\.}:${port}$"
	check "${hub} holds a handshake from ${spoke} that arrived over IPv4 on ${mesh}" arrives_over_ipv4 "${hub}" "${spoke}" "${mesh}"
}

expect_ipv6_hub() {
	local hub="$1" spoke="$2" mesh="$3" port="$4" address="$5"
	check "${spoke} dials ${hub} at [${address}]:${port} on ${mesh}" conf_has "${spoke}" "${mesh}" "^Endpoint = \[${address}\]:${port}$"
	check "${hub} holds a handshake from ${spoke} that arrived over IPv6 on ${mesh}" arrives_over_ipv6 "${hub}" "${spoke}" "${mesh}"
	check "${spoke} sizes ${mesh} for the 80-byte IPv6 tunnel header" mtu_leaves "${spoke}" "${mesh}" 80
}

expect_isolated() {
	local from="$1" to="$2" mesh="$3" via="$4" target
	target="$(address "${to}" "${mesh}")"
	if [[ -z "${target}" ]]; then
		check "${to} holds an address on ${mesh}" false
		return
	fi
	check "${from} does not ping ${to} at ${target} over ${mesh}" not pings "${from}" "${target}"
	check "${from} cannot open SSH to ${to} at ${target} over ${mesh}" ssh_never_connects "${from}" "${target}"
	check "WireGuard on ${from} refuses ${target} routed into ${via}" refused_by_wireguard "${from}" "${target}" "${via}"
	check "${from} still reaches ${to} on the underlay" pings "${from}" "${to}"
}
