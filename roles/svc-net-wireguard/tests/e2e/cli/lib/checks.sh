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

reaches_at() {
	local from="$1" to="$2" mesh="$3" target="$4"
	check "${from} pings ${to} at ${target} over ${mesh}" pings "${from}" "${target}"
	check "${from} opens SSH to ${target} over ${mesh} and lands on ${to}" lands_on "${from}" "${target}" "${to}"
	check "${from} pulls ${BULK_BYTES} bytes from ${to} at ${target} over ${mesh} intact" carries_bulk "${from}" "${to}" "${target}"
}

expect_reach() {
	local from="$1" to="$2" mesh="$3" target
	target="$(address "${to}" "${mesh}")"
	if [[ -z "${target}" ]]; then
		check "${to} holds an address on ${mesh}" false
		return
	fi
	reaches_at "${from}" "${to}" "${mesh}" "${target}"
}

expect_dual_reach() {
	local from="$1" to="$2" mesh="$3" target
	expect_reach "${from}" "${to}" "${mesh}"
	target="$(address6 "${to}" "${mesh}")"
	if [[ -z "${target}" ]]; then
		check "${to} holds an IPv6 address on ${mesh}" false
		return
	fi
	reaches_at "${from}" "${to}" "${mesh}" "${target}"
}

expect_dual_addressed() {
	local hub="$1" spoke="$2" mesh="$3" hub4 hub6 spoke4 spoke6 subnet subnet6
	hub4="$(address "${hub}" "${mesh}")"
	hub6="$(address6 "${hub}" "${mesh}")"
	spoke4="$(address "${spoke}" "${mesh}")"
	spoke6="$(address6 "${spoke}" "${mesh}")"
	if [[ -z "${hub4}" || -z "${hub6}" || -z "${spoke4}" || -z "${spoke6}" ]]; then
		check "${hub} and ${spoke} hold an IPv4 and an IPv6 address on ${mesh}" false
		return
	fi
	subnet="${hub4%.*}.0/24"
	subnet6="${hub6%::*}::/64"
	check "${hub} holds ${hub4}/24 and ${hub6}/64 on ${mesh}" conf_has "${hub}" "${mesh}" "^Address = ${hub4//./\\.}/24, ${hub6}/64$"
	check "${spoke} holds ${spoke4}/24 and ${spoke6}/64 on ${mesh}" conf_has "${spoke}" "${mesh}" "^Address = ${spoke4//./\\.}/24, ${spoke6}/64$"
	check "${hub} routes only ${spoke4}/32 and ${spoke6}/128 to ${spoke} on ${mesh}" conf_has "${hub}" "${mesh}" "^AllowedIPs = ${spoke4//./\\.}/32, ${spoke6}/128$"
	check "${spoke} routes ${subnet} and ${subnet6} to ${hub} on ${mesh}" conf_has "${spoke}" "${mesh}" "^AllowedIPs = ${subnet//./\\.}, ${subnet6}$"
	check "${spoke} carries a full-MTU IPv6 packet to ${hub6} over ${mesh} unfragmented" fits_unfragmented "${spoke}" "${hub6}" "${mesh}" 48
}

expect_dual_isolated() {
	local from="$1" to="$2" mesh="$3" via="$4" hub="$5" target
	for target in "$(address "${to}" "${mesh}")" "$(address6 "${to}" "${mesh}")"; do
		if [[ -z "${target}" ]]; then
			check "${to} holds an IPv4 and an IPv6 address on ${mesh}" false
			return
		fi
		check "${from} does not ping ${to} at ${target} over ${mesh}" not pings "${from}" "${target}"
		check "WireGuard on ${from} refuses ${target} routed into ${via}" refused_by_wireguard "${from}" "${target}" "${via}"
		check "${hub} drops what ${from} forges through ${via} to ${target}" dropped_by_hub "${from}" "${hub}" "${via}" "${target}"
	done
}

expect_hub_bounds_underlay() {
	local from="$1" to="$2" via="$3" hub="$4" target
	for target in "$(underlay_ipv4 "${from}" "${to}")" "$(underlay_ipv6 "${from}" "${to}")"; do
		if [[ -z "${target}" ]]; then
			check "${to} holds an IPv4 and an IPv6 underlay address" false
			return
		fi
		check "${hub} drops what ${from} forges through ${via} to ${to}'s underlay address ${target}" dropped_by_hub "${from}" "${hub}" "${via}" "${target}"
	done
}

expect_forwards_ipv6() {
	local hub="$1"
	check "${hub} forwards IPv6" forwards_ipv6 "${hub}"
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
