#!/usr/bin/env bash
# shellcheck shell=bash
#
# Usage: scope-netns.sh <resolver>

set -euo pipefail

RESOLVER="${1:?pass the resolver the namespaces query}"

namespace() {
	local name="$1" bridge="$2" prefix="$3"
	ip netns add "${name}"
	ip link add "${bridge}" type bridge
	ip addr add "${prefix}.1/24" dev "${bridge}"
	ip link set "${bridge}" up
	ip link add "${name}-h" type veth peer name "${name}-n"
	ip link set "${name}-h" master "${bridge}" up
	ip link set "${name}-n" netns "${name}"
	ip -n "${name}" link set lo up
	ip -n "${name}" addr add "${prefix}.2/24" dev "${name}-n"
	ip -n "${name}" link set "${name}-n" up
	ip -n "${name}" route add default via "${prefix}.1"
	mkdir -p "/etc/netns/${name}"
	printf 'nameserver %s\noptions timeout:2 attempts:1\n' "${RESOLVER}" >"/etc/netns/${name}/resolv.conf"
}

leg() {
	local name="$1" bridge="$2" address="$3"
	ip link add "${name}-${bridge}" type veth peer name "${bridge}-n"
	ip link set "${name}-${bridge}" master "${bridge}" up
	ip link set "${bridge}-n" netns "${name}"
	ip -n "${name}" addr add "${address}/24" dev "${bridge}-n"
	ip -n "${name}" link set "${bridge}-n" up
}

namespace scope scopebr0 192.168.250
namespace other otherbr0 192.168.252
ip netns add dual
ip -n dual link set lo up
leg dual scopebr0 192.168.250.3
leg dual otherbr0 192.168.252.3
ip -n dual route add default via 192.168.250.1
mkdir -p /etc/netns/dual
printf 'nameserver %s\noptions timeout:2 attempts:1\n' "${RESOLVER}" >/etc/netns/dual/resolv.conf
