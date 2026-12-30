#!/usr/bin/env bash
# shellcheck shell=bash
#
# Expects from test.sh: COMPOSE_FILE, PREFIX, NETWORK, SUBNET_IPV6, HOST_I,
# HOST_II, HOST_III and HOSTS.

IPV6_FORWARDING_ALL=/proc/sys/net/ipv6/conf/all/forwarding
IPV6_FORWARDING_DEFAULT=/proc/sys/net/ipv6/conf/default/forwarding
IPV6_FORWARDING_KNOBS=()
IPV6_FORWARDING_BEFORE=()

forward_ipv6() {
	local knob
	IPV6_FORWARDING_KNOBS=("${IPV6_FORWARDING_ALL}" "${IPV6_FORWARDING_DEFAULT}")
	for knob in /proc/sys/net/ipv6/conf/*/forwarding; do
		if [[ "${knob}" != "${IPV6_FORWARDING_ALL}" && "${knob}" != "${IPV6_FORWARDING_DEFAULT}" ]]; then
			IPV6_FORWARDING_KNOBS+=("${knob}")
		fi
	done
	for knob in "${IPV6_FORWARDING_KNOBS[@]}"; do
		IPV6_FORWARDING_BEFORE+=("$(<"${knob}")")
	done
	printf '1\n' >"${IPV6_FORWARDING_ALL}"
	printf '1\n' >"${IPV6_FORWARDING_DEFAULT}"
}

restore_ipv6_forwarding() {
	local index knob
	for index in "${!IPV6_FORWARDING_BEFORE[@]}"; do
		knob="${IPV6_FORWARDING_KNOBS[${index}]}"
		if [[ -e "${knob}" ]]; then
			printf '%s\n' "${IPV6_FORWARDING_BEFORE[${index}]}" >"${knob}"
		fi
	done
}

hosts_compose() {
	HOST_I="${HOST_I}" HOST_II="${HOST_II}" HOST_III="${HOST_III}" NETWORK="${NETWORK}" \
		SUBNET_IPV6="${SUBNET_IPV6}" \
		container compose --file "${COMPOSE_FILE}" --project-name "${PREFIX}" "$@"
}

resolve_only_over_ipv6() {
	local host="$1" name="$2" address="$3"
	on "${host}" sh -c "printf '%s %s\n' '${address}' '${name}' >>/etc/hosts"
}

without_ipv6_route() {
	on "$1" ip -6 route add unreachable "$2/128"
}

with_ipv6_route() {
	on "$1" ip -6 route del unreachable "$2/128"
}

on() {
	local host="$1"
	shift
	container exec "${host}" "$@"
}

provision_host() {
	local host="$1"
	on "${host}" sh -c 'rm -rf /var/lib/apt/lists/* \
		&& apt-get -o Acquire::Retries=3 update -qq \
		&& apt-get -o Acquire::Retries=3 install -y -qq --no-install-recommends \
			python3 openssh-server \
		&& mkdir -p /run/sshd /root/.ssh \
		&& chmod 700 /root/.ssh \
		&& ssh-keygen -q -t ed25519 -N "" -f /root/.ssh/id_ed25519 \
		&& /usr/sbin/sshd' >/dev/null
}

authorize_every_host() {
	local host keys=""
	for host in "${HOSTS[@]}"; do
		keys+="$(on "${host}" cat /root/.ssh/id_ed25519.pub)"$'\n'
	done
	for host in "${HOSTS[@]}"; do
		printf '%s' "${keys}" | container exec -i "${host}" \
			sh -c 'cat >/root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys'
	done
}
