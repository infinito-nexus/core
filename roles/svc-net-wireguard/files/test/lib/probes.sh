#!/usr/bin/env bash
# shellcheck shell=bash
#
# Expects from test.sh: BULK_BYTES, PING_COUNT, SSH_TIMEOUT, PYTHON,
# REPO_ROOT, DIR, WORK, INV, the inventory of the running scenario,
# FIREWALL_TABLE, the nft table the role loads, deploy_mesh(), and on()
# from lib/hosts.sh.

SSH_ARGS=()

repo_python() {
	PYTHONPATH="${REPO_ROOT}" "${PYTHON}" "$@"
}

mesh_helper() {
	repo_python "${DIR}/mesh.py" "$@"
}

load_mesh_ssh_args() {
	mapfile -t SSH_ARGS < <(mesh_helper ssh-args)
	SSH_ARGS+=(-o BatchMode=yes -o "ConnectTimeout=${SSH_TIMEOUT}")
}

address() {
	mesh_helper address "${INV}/host_vars" "$1" "$2"
}

address6() {
	mesh_helper address6 "${INV}/host_vars" "$1" "$2"
}

ip_family() {
	if [[ "$1" == *:* ]]; then
		printf -- '-6'
	else
		printf -- '-4'
	fi
}

host_route() {
	if [[ "$1" == *:* ]]; then
		printf '%s/128' "$1"
	else
		printf '%s/32' "$1"
	fi
}

routes_of() {
	local host="$1" mesh="$2" key="$3"
	on "${host}" wg show "${mesh}" allowed-ips |
		awk -v key="${key}" '$1 == key { out = $2; for (i = 3; i <= NF; i++) out = out "," $i; print out }'
}

drop_count() {
	on "$1" nft list chain inet "${FIREWALL_TABLE}" "mesh_$2" |
		awk '/counter packets [0-9]+ bytes [0-9]+ drop/ { for (i = 1; i < NF; i++) if ($i == "packets") print $(i + 1) }'
}

conf_path() {
	printf '/etc/wireguard/%s.conf' "$1"
}

conf_has() {
	on "$1" grep -q -E "$3" "$(conf_path "$2")"
}

underlay_ipv4() {
	on "$1" getent ahostsv4 "$2" | awk 'NR == 1 { print $1 }'
}

underlay_ipv6() {
	on "$1" getent ahostsv6 "$2" | awk 'NR == 1 { print $1 }'
}

dual_stack() {
	[[ -n "$(underlay_ipv4 "$1" "$2")" && -n "$(underlay_ipv6 "$1" "$2")" ]]
}

arrives_over() {
	local hub="$1" spoke="$2" mesh="$3" shape="$4" key
	key="$(on "${spoke}" wg show "${mesh}" public-key)"
	on "${hub}" wg show "${mesh}" endpoints |
		awk -v key="${key}" -v shape="${shape}" '$1 == key && $2 ~ shape { found = 1 } END { exit !found }'
}

arrives_over_ipv4() {
	arrives_over "$1" "$2" "$3" '^[0-9]+[.][0-9]+[.][0-9]+[.][0-9]+:'
}

arrives_over_ipv6() {
	arrives_over "$1" "$2" "$3" '^[[]'
}

deploy_fails_with() {
	local pattern="$1" hosts="$2" log="${WORK}/refused-deploy.log"
	shift 2
	if deploy_mesh "${hosts}" "$@" 2>&1 | tee "${log}"; then
		return 1
	fi
	sed -E 's/\x1b\[[0-9;]*m//g' "${log}" | tr -s '[:space:]' ' ' | grep -q -F -- "${pattern}"
}

mtu_leaves() {
	local host="$1" mesh="$2" header="$3" link tunnel
	link="$(on "${host}" cat /sys/class/net/eth0/mtu)"
	tunnel="$(on "${host}" cat "/sys/class/net/${mesh}/mtu")"
	[[ -n "${link}" && "${tunnel}" == "$((link - header))" ]]
}

pings() {
	local family=()
	if [[ "$2" == *:* ]]; then
		family=(-6)
	fi
	on "$1" ping "${family[@]}" -c "${PING_COUNT}" -W 2 "$2" >/dev/null 2>&1
}

forwards_ipv6() {
	[[ "$(on "$1" cat /proc/sys/net/ipv6/conf/all/forwarding)" == 1 ]]
}

fits_unfragmented() {
	local from="$1" target="$2" mesh="$3" header="$4" mtu
	mtu="$(on "${from}" cat "/sys/class/net/${mesh}/mtu")"
	on "${from}" ping "$(ip_family "${target}")" -c 2 -W 2 -M "do" -s "$((mtu - header))" "${target}" >/dev/null 2>&1
}

ssh_to() {
	local from="$1" target="$2"
	shift 2
	on "${from}" ssh -n "${SSH_ARGS[@]}" "root@${target}" "$@"
}

lands_on() {
	[[ "$(ssh_to "$1" "$2" cat /etc/hostname 2>/dev/null)" == "$3" ]]
}

carries_bulk() {
	local from="$1" to="$2" target="$3" sent received
	sent="$(on "${to}" sh -c "head -c ${BULK_BYTES} /dev/urandom >/tmp/mesh-bulk && sha256sum </tmp/mesh-bulk")"
	received="$(ssh_to "${from}" "${target}" cat /tmp/mesh-bulk | sha256sum)"
	[[ -n "${sent}" && "${sent}" == "${received}" ]]
}

ssh_never_connects() {
	local output
	if output="$(ssh_to "$1" "$2" true 2>&1)"; then
		return 1
	fi
	[[ "${output}" != *"Permission denied"* ]]
}

refused_by_wireguard() {
	local from="$1" target="$2" via="$3" family route output
	family="$(ip_family "${target}")"
	route="$(host_route "${target}")"
	on "${from}" ip "${family}" route add "${route}" dev "${via}"
	output="$(on "${from}" bash -c "echo probe >/dev/udp/${target}/9" 2>&1)"
	on "${from}" ip "${family}" route del "${route}" dev "${via}"
	[[ "${output}" == *"Required key not available"* ]]
}

dropped_by_hub() {
	local spoke="$1" hub="$2" mesh="$3" target="$4" family route key routes before after reached=0
	family="$(ip_family "${target}")"
	route="$(host_route "${target}")"
	key="$(on "${hub}" wg show "${mesh}" public-key)"
	routes="$(routes_of "${spoke}" "${mesh}" "${key}")"
	before="$(drop_count "${hub}" "${mesh}")"
	on "${spoke}" wg set "${mesh}" peer "${key}" allowed-ips "${routes},${route}"
	on "${spoke}" ip "${family}" route add "${route}" dev "${mesh}"
	if on "${spoke}" ping "${family}" -c "${PING_COUNT}" -W 2 "${target}" >/dev/null 2>&1; then
		reached=1
	fi
	on "${spoke}" ip "${family}" route del "${route}" dev "${mesh}"
	on "${spoke}" wg set "${mesh}" peer "${key}" allowed-ips "${routes}"
	after="$(drop_count "${hub}" "${mesh}")"
	[[ "${reached}" == 0 && -n "${before}" && -n "${after}" ]] && ((after - before >= PING_COUNT))
}
