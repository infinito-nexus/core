#!/usr/bin/env bash
# Arguments:
#   $1 STACK_NAME  stack whose overlay networks must be gone from this node
set -euo pipefail

STACK_NAME="${1:?usage: 04_stack_net_gone.sh STACK_NAME}"

stack_nets() {
	docker network ls -q --filter "label=com.docker.stack.namespace=${STACK_NAME}"
}

wait_gone() {
	for _ in $(seq 1 "$1"); do
		[ -z "$(stack_nets)" ] && return 0
		sleep 2
	done
	return 1
}

node="$(hostname)"
wait_gone 60 && exit 0

echo "    ${node}: stale ${STACK_NAME} networks $(stack_nets | tr '\n' ' ')after 120s; restarting dockerd"
systemctl restart docker
if ! wait_gone 60; then
	echo "FAILURE: ${node} still holds ${STACK_NAME} networks after a dockerd restart"
	docker network ls --filter "label=com.docker.stack.namespace=${STACK_NAME}"
	exit 1
fi
echo "    ${node}: ${STACK_NAME} networks gone after dockerd restart"
