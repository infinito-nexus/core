#!/usr/bin/env bash
# shellcheck shell=bash
#
# Expects from test.sh: DIR, WORK, PREFIX, MESH_ROLE, PYTHON and deploy_mesh(),
# on() and provision_host() from lib/hosts.sh, repo_python() and address()
# from lib/probes.sh, and check() and not() from lib/checks.sh. Sets INV to the
# provider scenario's inventory.

PROVIDER_DIR="${DIR}/provider"
PROVIDER_PREFIX="${PREFIX}-provider"
CLIENT="${PROVIDER_PREFIX}-client"
LANBOX="${PROVIDER_PREFIX}-lanbox"
ROUTER="${PROVIDER_PREFIX}-router"
PROVIDER="${PROVIDER_PREFIX}-vpn"
INTERNET="${PROVIDER_PREFIX}-internet"
CENTRAL="${PROVIDER_PREFIX}-central"
CLIENT_IMAGE="${PROVIDER_PREFIX}-client"

ROUTER_LAN=192.168.251.2
ROUTER_WAN=198.51.100.2
LANBOX_LAN=192.168.251.20
LANBOX_LAN6=fd00:251::20
CLIENT_LAN6=fd00:251::10
PROVIDER_WAN=198.51.100.10
CENTRAL_WAN=198.51.100.20
INTERNET_WAN=198.51.100.30
PROVIDER_TUNNEL=10.64.0.1
CLIENT_TUNNEL=10.64.0.2
PROVIDER_PORT=51820
SCOPE_SUBNET=192.168.250.0/24
SCOPE_MEMBER=192.168.250.2
SCOPE_GATEWAY=192.168.250.1
OTHER_MEMBER=192.168.252.2
OTHER_GATEWAY=192.168.252.1
OTHER_MEMBER6=fd00:252::2
TUNNEL_UNIT=wg-quick@wg-provider.service
KILLSWITCH_TABLE=infinito_svc_net_wireguard
DNS_LOG=/var/log/dnsmasq.log
TIMEOUT=5

provider_compose() {
	CLIENT="${CLIENT}" LANBOX="${LANBOX}" ROUTER="${ROUTER}" PROVIDER="${PROVIDER}" \
		INTERNET="${INTERNET}" CENTRAL="${CENTRAL}" CLIENT_IMAGE="${CLIENT_IMAGE}" \
		LAN_NETWORK="${PROVIDER_PREFIX}-lan" WAN_NETWORK="${PROVIDER_PREFIX}-wan" \
		container compose --file "${PROVIDER_DIR}/compose.yml" --project-name "${PROVIDER_PREFIX}" "$@"
}

provider_cleanup() {
	provider_compose down --remove-orphans --rmi local >/dev/null 2>&1
}

wait_until() {
	local tries="$1"
	shift
	while ((tries > 0)); do
		if "$@" >/dev/null 2>&1; then
			return 0
		fi
		tries=$((tries - 1))
		sleep 2
	done
	return 1
}

install_on() {
	local host="$1"
	shift
	on "${host}" sh -c "apt-get -o Acquire::Retries=3 update -qq \
		&& DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y -qq --no-install-recommends $*" >/dev/null
}

copy_to() {
	container exec -i "$1" sh -c "cat >'$3' && chmod $4 '$3'" <"$2"
}

serve_echo() {
	local host="$1"
	shift
	copy_to "${host}" "${PROVIDER_DIR}/echo.py" /usr/local/bin/echo.py 0755
	on "${host}" sh -c "nohup python3 /usr/local/bin/echo.py $* >/dev/null 2>&1 &"
}

ifname_of() {
	on "$1" ip -o -4 addr show | awk -v address="$2" '$4 ~ "^"address"/" { print $2 }'
}

fetch() {
	local host="$1" url="$2"
	on "${host}" curl -sS --max-time "${TIMEOUT}" "${url}"
}

scope_fetch() {
	on "${CLIENT}" ip netns exec scope curl -sS --max-time "${TIMEOUT}" "$1"
}

reports() {
	local expected="$1"
	shift
	[[ "$("$@" 2>/dev/null)" == "${expected}" ]]
}

reaches() {
	"$@" >/dev/null 2>&1
}

scope_resolves() {
	on "${CLIENT}" ip netns exec scope getent hosts "$1"
}

scope_dig() {
	on "${CLIENT}" ip netns exec scope dig +time=2 +tries=1 "$@"
}

logged() {
	on "$1" grep -q -F "$2" "${DNS_LOG}"
}

tunnel() {
	on "${CLIENT}" systemctl "$1" "${TUNNEL_UNIT}"
	if [[ "$1" == "start" ]]; then
		wait_until 30 reaches scope_fetch "http://${INTERNET_WAN}/"
	fi
}

start_router() {
	local wan
	install_on "${ROUTER}" dnsmasq nftables python3 iproute2 curl
	wan="$(ifname_of "${ROUTER}" "${ROUTER_WAN}")"
	on "${ROUTER}" sysctl -q -w net.ipv4.ip_forward=1
	on "${ROUTER}" ip route replace default via 198.51.100.1
	on "${ROUTER}" nft add table ip lab
	on "${ROUTER}" nft add chain ip lab postrouting '{ type nat hook postrouting priority srcnat; }'
	on "${ROUTER}" nft add rule ip lab postrouting oifname "${wan}" masquerade
	on "${ROUTER}" sh -c "printf '%s\n' user=root bind-dynamic listen-address=${ROUTER_LAN} no-resolv \
		server=127.0.0.11 log-queries log-facility=${DNS_LOG} address=/host-a.test/${INTERNET_WAN} \
		>/etc/dnsmasq.d/lab.conf"
	on "${ROUTER}" dnsmasq --conf-file=/etc/dnsmasq.d/lab.conf
	serve_echo "${ROUTER}" 9002
}

provider_tunnel_up() {
	on "${PROVIDER}" ip link add wg0 type wireguard
	on "${PROVIDER}" wg set wg0 private-key /root/server.key listen-port "${PROVIDER_PORT}" \
		peer "$(cat "${WORK}/client.pub")" allowed-ips "${CLIENT_TUNNEL}/32"
	on "${PROVIDER}" ip addr add "${PROVIDER_TUNNEL}/24" dev wg0
	on "${PROVIDER}" ip link set wg0 up
}

start_provider() {
	local wan
	install_on "${PROVIDER}" wireguard-tools nftables dnsmasq iproute2
	on "${PROVIDER}" sh -c 'umask 077 && wg genkey >/root/server.key && wg pubkey </root/server.key >/root/server.pub'
	(
		umask 077
		on "${PROVIDER}" wg genkey >"${WORK}/client.key"
	)
	container exec -i "${PROVIDER}" wg pubkey <"${WORK}/client.key" >"${WORK}/client.pub"
	on "${PROVIDER}" cat /root/server.pub >"${WORK}/server.pub"
	provider_tunnel_up
	wan="$(ifname_of "${PROVIDER}" "${PROVIDER_WAN}")"
	on "${PROVIDER}" sysctl -q -w net.ipv4.ip_forward=1
	on "${PROVIDER}" nft add table ip lab
	on "${PROVIDER}" nft add chain ip lab prerouting '{ type nat hook prerouting priority dstnat; }'
	on "${PROVIDER}" nft add chain ip lab postrouting '{ type nat hook postrouting priority srcnat; }'
	on "${PROVIDER}" nft add rule ip lab prerouting iifname "${wan}" tcp dport '{ 51413, 51414 }' dnat to "${CLIENT_TUNNEL}"
	on "${PROVIDER}" nft add rule ip lab postrouting oifname "${wan}" ip saddr 10.64.0.0/24 masquerade
	on "${PROVIDER}" sh -c "printf '%s\n' user=root bind-dynamic listen-address=${PROVIDER_TUNNEL} \
		no-resolv log-queries log-facility=${DNS_LOG} address=/test/${INTERNET_WAN} \
		>/etc/dnsmasq.d/lab.conf"
	on "${PROVIDER}" dnsmasq --conf-file=/etc/dnsmasq.d/lab.conf
}

start_lanbox() {
	install_on "${LANBOX}" python3 iproute2 curl
	on "${LANBOX}" ip route add "${SCOPE_SUBNET}" via 192.168.251.10
	on "${LANBOX}" ip -6 route add fd00:250::/64 via "${CLIENT_LAN6}"
	on "${LANBOX}" ip -6 route add fd00:252::/64 via "${CLIENT_LAN6}"
	serve_echo "${LANBOX}" 9000 9001
}

start_client() {
	local unit
	wait_until 60 on "${CLIENT}" systemctl is-active --quiet multi-user.target
	copy_to "${CLIENT}" "${PROVIDER_DIR}/echo.py" /usr/local/bin/echo.py 0755
	copy_to "${CLIENT}" "${PROVIDER_DIR}/scope/netns.sh" /usr/local/sbin/scope-netns.sh 0755
	for unit in lab-uplink host-listener; do
		copy_to "${CLIENT}" "${PROVIDER_DIR}/${unit}.service" "/etc/systemd/system/${unit}.service" 0644
	done
	for unit in netns listeners; do
		copy_to "${CLIENT}" "${PROVIDER_DIR}/scope/${unit}.service" "/etc/systemd/system/scope-${unit}.service" 0644
	done
	on "${CLIENT}" systemctl daemon-reload
	on "${CLIENT}" systemctl enable --now lab-uplink.service scope-netns.service scope-listeners.service host-listener.service
}

write_provider_file() {
	local enabled="$1" file="${WORK}/provider.yml"
	(
		umask 077
		{
			printf 'member: CLIENT\nprofile:\n'
			printf '  enabled: %s\n' "${enabled}"
			printf '  address: "%s/32"\n' "${CLIENT_TUNNEL}"
			printf '  public_key: "%s"\n' "$(cat "${WORK}/server.pub")"
			printf '  endpoint: {host: "%s", port: %s}\n' "${PROVIDER_WAN}" "${PROVIDER_PORT}"
			printf '  allowed_ips: ["0.0.0.0/0"]\n'
			printf '  dns: ["%s"]\n' "${PROVIDER_TUNNEL}"
			printf '  scope:\n    roles: []\n    bridges: [{name: scopebr0, subnet: "%s"}]\n' "${SCOPE_SUBNET}"
			printf '  forwards: [{port: 51413, protocol: tcp, target: "%s", target_port: 51413}]\n' "${SCOPE_MEMBER}"
			printf '  lan_ports: [{port: 8080, protocol: tcp}]\n'
			printf '  lan_egress: [{address: "%s", port: 9000, protocol: tcp}]\n' "${LANBOX_LAN}"
			printf '  mesh: [{mesh: delta, host: "%s", port: 4000, protocol: tcp}]\n' "${CENTRAL}"
			printf 'credentials:\n  provider_private_key: "%s"\n  provider_preshared_key: ""\n' "$(cat "${WORK}/client.key")"
		} >"${file}"
	)
}

deploy_provider_layout() {
	local enabled="$1"
	INV="${WORK}/provider"
	write_provider_file "${enabled}"
	echo "[INFO] writing the provider inventory with provider.enabled: ${enabled}"
	repo_python "${DIR}/inventory.py" "${DIR}/layout/provider.yml" "${INV}" "${MESH_ROLE}" \
		"provider=${WORK}/provider.yml" "CLIENT=${CLIENT}" "CENTRAL=${CENTRAL}"
	"${PYTHON}" -m cli.administration.inventory.mesh \
		--inventory "${INV}/devices.yml" \
		--host-vars-dir "${INV}/host_vars" \
		--vault-password-file "${WORK}/.password" \
		--endpoint "${CENTRAL}=${CENTRAL_WAN}"
	deploy_mesh "${CENTRAL}"
	deploy_mesh "${CLIENT}"
}

expect_scope_egress_via_provider() {
	check "expect_scope_egress_via_provider: scope reaches internet as the provider ${PROVIDER_WAN}" \
		reports "${PROVIDER_WAN}" scope_fetch "http://${INTERNET_WAN}/"
	check "expect_scope_egress_via_provider: the client host reaches internet as the router ${ROUTER_WAN}" \
		reports "${ROUTER_WAN}" fetch "${CLIENT}" "http://${INTERNET_WAN}/"
	on "${CLIENT}" ip -4 rule del priority 32101 from "${SCOPE_SUBNET}" lookup 51820
	check "expect_scope_egress_via_provider: without the scope rule the scope request fails instead of leaving through the router" \
		not reaches scope_fetch "http://${INTERNET_WAN}/"
	on "${CLIENT}" ip -4 rule add priority 32101 from "${SCOPE_SUBNET}" lookup 51820
}

dual_fetch() {
	on "${CLIENT}" ip netns exec dual curl -sS --max-time "${TIMEOUT}" "$1"
}

expect_dual_homed_scope() {
	check "expect_dual_homed_scope: dual, on scope and other, reaches internet as the provider ${PROVIDER_WAN}" \
		reports "${PROVIDER_WAN}" dual_fetch "http://${INTERNET_WAN}/"
	check "expect_dual_homed_scope: dual reaches other's member on the shared bridge" \
		reaches on "${CLIENT}" ip netns exec dual ping -c 1 -W 2 "${OTHER_MEMBER}"
	check "expect_dual_homed_scope: dual resolves dual-a.test through the provider only" \
		reaches on "${CLIENT}" ip netns exec dual getent hosts dual-a.test
	check "expect_dual_homed_scope: dual-a.test stays out of the router's query log" \
		not logged "${ROUTER}" dual-a.test
	tunnel stop
	check "expect_dual_homed_scope (tunnel stopped): dual does not reach internet" \
		not reaches dual_fetch "http://${INTERNET_WAN}/"
	tunnel start
	on "${CLIENT}" ip -n dual route replace default via "${OTHER_GATEWAY}"
	check "expect_dual_homed_scope: control, with the gateway on other dual leaves as the router, so the pin carries this path" \
		reports "${ROUTER_WAN}" dual_fetch "http://${INTERNET_WAN}/"
	on "${CLIENT}" ip -n dual route replace default via "${SCOPE_GATEWAY}"
}

killswitch_holds() {
	local situation="$1"
	check "expect_killswitch_closed (${situation}): scope does not reach internet" \
		not reaches scope_fetch "http://${INTERNET_WAN}/"
	check "expect_killswitch_closed (${situation}): scope resolves no leak-a.test" \
		not scope_resolves leak-a.test
	check "expect_killswitch_closed (${situation}): the router's query log holds no leak-a.test" \
		not logged "${ROUTER}" leak-a.test
	check "expect_killswitch_closed (${situation}): the client host still reaches internet" \
		reports "${ROUTER_WAN}" fetch "${CLIENT}" "http://${INTERNET_WAN}/"
	check "expect_killswitch_closed (${situation}): the client host resolves host-a.test through the router" \
		reaches on "${CLIENT}" getent hosts host-a.test
}

expect_killswitch_closed() {
	tunnel stop
	killswitch_holds "tunnel stopped"
	tunnel start
	on "${PROVIDER}" ip link del wg0
	killswitch_holds "provider wg0 deleted"
	provider_tunnel_up
	check "expect_killswitch_closed: scope leaves through the provider again once its wg0 returns" \
		wait_until 30 reports "${PROVIDER_WAN}" scope_fetch "http://${INTERNET_WAN}/"
}

expect_no_dns_leak() {
	check "expect_no_dns_leak: scope resolves leak-b.test with the router as its resolver" \
		reaches scope_resolves leak-b.test
	check "expect_no_dns_leak: leak-b.test lands in the provider's query log" \
		logged "${PROVIDER}" leak-b.test
	check "expect_no_dns_leak: leak-b.test stays out of the router's query log" \
		not logged "${ROUTER}" leak-b.test
}

expect_forward_reaches_target() {
	check "expect_forward_reaches_target: internet reaches the scope's 51413 through the provider" \
		reports "${INTERNET_WAN}" fetch "${INTERNET}" "http://${PROVIDER_WAN}:51413/"
	check "expect_forward_reaches_target: the provider's 51414 reaches neither the scope nor the client host" \
		not reaches fetch "${INTERNET}" "http://${PROVIDER_WAN}:51414/"
}

expect_lan_allowlist() {
	local state
	for state in up down; do
		if [[ "${state}" == "down" ]]; then
			tunnel stop
		fi
		check "expect_lan_allowlist (tunnel ${state}): lanbox reaches the scope on 8080" \
			reports "${LANBOX_LAN}" fetch "${LANBOX}" "http://${SCOPE_MEMBER}:8080/"
		check "expect_lan_allowlist (tunnel ${state}): lanbox does not reach the scope on 8081" \
			not reaches fetch "${LANBOX}" "http://${SCOPE_MEMBER}:8081/"
	done
	tunnel start
}

expect_lan_egress_allowlist() {
	local state
	for state in up down; do
		if [[ "${state}" == "down" ]]; then
			tunnel stop
		fi
		check "expect_lan_egress_allowlist (tunnel ${state}): scope reaches lanbox on 9000" \
			reaches scope_fetch "http://${LANBOX_LAN}:9000/"
		check "expect_lan_egress_allowlist (tunnel ${state}): scope does not reach lanbox on 9001" \
			not reaches scope_fetch "http://${LANBOX_LAN}:9001/"
		check "expect_lan_egress_allowlist (tunnel ${state}): scope does not reach the router on 9002" \
			not reaches scope_fetch "http://${ROUTER_LAN}:9002/"
		if [[ "${state}" == "up" ]]; then
			check "expect_lan_egress_allowlist (tunnel up): scope's TCP 53 to the router is answered through the tunnel" \
				reaches scope_dig +tcp "@${ROUTER_LAN}" lan-up.test
		else
			check "expect_lan_egress_allowlist (tunnel down): scope's TCP 53 to the router goes unanswered" \
				not reaches scope_dig +tcp "@${ROUTER_LAN}" lan-down.test
		fi
		check "expect_lan_egress_allowlist (tunnel ${state}): scope's TCP 53 to the router never reaches the router" \
			not logged "${ROUTER}" "lan-${state}.test"
	done
	tunnel start
}

ipv6_namespace() {
	local name="$1" bridge="$2" network="$3"
	on "${CLIENT}" sysctl -q -w "net.ipv6.conf.${bridge}.disable_ipv6=0"
	on "${CLIENT}" ip -6 addr add "${network}::1/64" dev "${bridge}" nodad
	on "${CLIENT}" ip netns exec "${name}" sysctl -q -w "net.ipv6.conf.${name}-n.disable_ipv6=0"
	on "${CLIENT}" ip -n "${name}" -6 addr add "${network}::2/64" dev "${name}-n" nodad
	on "${CLIENT}" ip -n "${name}" -6 route add default via "${network}::1"
}

expect_ipv6_closed() {
	local url="http://[${LANBOX_LAN6}]:9000/"
	on "${CLIENT}" sysctl -q -w net.ipv6.conf.all.forwarding=1
	ipv6_namespace scope scopebr0 fd00:250
	ipv6_namespace other otherbr0 fd00:252
	check "expect_ipv6_closed: scope does not reach lanbox over IPv6" \
		not reaches on "${CLIENT}" ip netns exec scope curl -sS --max-time "${TIMEOUT}" "${url}"
	check "expect_ipv6_closed: other, no scope, reaches lanbox over IPv6" \
		reports "${OTHER_MEMBER6}" on "${CLIENT}" ip netns exec other curl -sS --max-time "${TIMEOUT}" "${url}"
	check "expect_ipv6_closed: the client host reaches lanbox over IPv6" \
		reports "${CLIENT_LAN6}" fetch "${CLIENT}" "${url}"
}

expect_mesh_coexists() {
	local central_mesh peer allowed
	central_mesh="$(address "${CENTRAL}" delta)"
	peer="$(on "${CLIENT}" wg show delta peers)"
	allowed="$(on "${CLIENT}" wg show delta allowed-ips | awk '{ $1 = ""; sub(/^ /, ""); gsub(/ /, ","); print }')"
	tunnel stop
	check "expect_mesh_coexists: scope reaches central on 4000 over delta" \
		reaches scope_fetch "http://${central_mesh}:4000/"
	check "expect_mesh_coexists: scope does not reach central on 4001" \
		not reaches scope_fetch "http://${central_mesh}:4001/"
	on "${CENTRAL}" nft add table ip lab
	on "${CENTRAL}" nft add chain ip lab postrouting '{ type nat hook postrouting priority srcnat; }'
	on "${CENTRAL}" nft add rule ip lab postrouting oifname "$(ifname_of "${CENTRAL}" "${CENTRAL_WAN}")" masquerade
	on "${CLIENT}" wg set delta peer "${peer}" allowed-ips "${allowed},${INTERNET_WAN}/32"
	on "${CLIENT}" ip route add "${INTERNET_WAN}/32" dev delta
	check "expect_mesh_coexists: the client host reaches internet through central once the mesh routes it" \
		reports "${CENTRAL_WAN}" fetch "${CLIENT}" "http://${INTERNET_WAN}/"
	check "expect_mesh_coexists: scope still does not reach internet over the mesh" \
		not reaches scope_fetch "http://${INTERNET_WAN}/"
	on "${CLIENT}" ip route del "${INTERNET_WAN}/32" dev delta
	on "${CLIENT}" wg set delta peer "${peer}" allowed-ips "${allowed}"
	on "${CENTRAL}" nft delete table ip lab
	tunnel start
}

restart_client() {
	container restart "${CLIENT}" >/dev/null
	wait_until 60 on "${CLIENT}" systemctl is-active --quiet scope-listeners.service
}

expect_boot_closed() {
	on "${CLIENT}" systemctl disable --now "${TUNNEL_UNIT}"
	restart_client
	check "expect_boot_closed: nftables.service brings the killswitch table back at boot" \
		reaches on "${CLIENT}" nft list table inet "${KILLSWITCH_TABLE}"
	check "expect_boot_closed: scope reaches no internet address after the restart" \
		not reaches scope_fetch "http://${INTERNET_WAN}/"
	check "expect_boot_closed: scope reaches no resolver after the restart" \
		not reaches scope_dig "@${ROUTER_LAN}" host-a.test
	check "expect_boot_closed: the client host reaches internet after the restart" \
		reports "${ROUTER_WAN}" fetch "${CLIENT}" "http://${INTERNET_WAN}/"
	on "${CLIENT}" systemctl enable --now "${TUNNEL_UNIT}"
	restart_client
	check "expect_boot_closed: after a second restart scope reaches internet through the provider without a redeploy" \
		wait_until 30 reports "${PROVIDER_WAN}" scope_fetch "http://${INTERNET_WAN}/"
}

expect_disable_removes_everything() {
	deploy_provider_layout false
	check "expect_disable_removes_everything: wg-provider is gone" \
		not on "${CLIENT}" ip link show wg-provider
	check "expect_disable_removes_everything: /etc/wireguard/wg-provider.conf is gone" \
		not on "${CLIENT}" test -e /etc/wireguard/wg-provider.conf
	check "expect_disable_removes_everything: /etc/nftables.d/svc-net-wireguard.conf is gone" \
		not on "${CLIENT}" test -e /etc/nftables.d/svc-net-wireguard.conf
	check "expect_disable_removes_everything: the killswitch table is gone" \
		not on "${CLIENT}" nft list table inet "${KILLSWITCH_TABLE}"
}

run_provider_scenario() {
	echo "[INFO] starting the provider scenario from ${PROVIDER_DIR}/compose.yml"
	provider_compose up --detach --build --quiet-pull >/dev/null
	start_router
	start_provider
	start_lanbox
	install_on "${INTERNET}" python3 curl
	serve_echo "${INTERNET}" 80
	provision_host "${CENTRAL}"
	install_on "${CENTRAL}" nftables curl
	start_client
	deploy_provider_layout true
	serve_echo "${CENTRAL}" 4000 4001

	expect_scope_egress_via_provider
	expect_no_dns_leak
	expect_dual_homed_scope
	expect_forward_reaches_target
	expect_lan_allowlist
	expect_lan_egress_allowlist
	expect_ipv6_closed
	expect_killswitch_closed
	expect_mesh_coexists
	expect_boot_closed
	expect_disable_removes_everything
}
