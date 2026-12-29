#!/usr/bin/env bash
# Usage: reserve_compose_ports.sh COMPOSE_FILE
#   COMPOSE_FILE  compose file whose published host ports the kernel must not hand out as source ports
set -euo pipefail

COMPOSE_FILE="${1:?COMPOSE_FILE is required - name the compose file that publishes the host ports at the call site}"
KEY=net.ipv4.ip_local_reserved_ports

ports="$(sed -nE 's/^[[:space:]]+- "[^"]*[:}]([0-9]+(-[0-9]+)?):[0-9]+(-[0-9]+)?(\/(tcp|udp))?"$/\1/p' "${COMPOSE_FILE}" | sort -u | sort -n | paste -sd, -)"
if [ -z "${ports}" ]; then
	echo "::error::${COMPOSE_FILE} publishes no host port" >&2
	exit 1
fi

current="$(sysctl -n "${KEY}")"
sudo sysctl -w "${KEY}=${current:+${current},}${ports}" >/dev/null
echo "${KEY} reserves ${ports}"
