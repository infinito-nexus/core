#!/usr/bin/env bash
# Arguments:
#   $1 STACK_NAME  stack whose overlay networks must be gone from this node
set -euo pipefail

STACK_NAME="${1:?usage: 04_stack/net_gone.sh STACK_NAME}"
LABEL="label=com.docker.stack.namespace=${STACK_NAME}"
node="$(uname -n)"

wait_gone() {
	local nets
	for _ in $(seq 1 "$1"); do
		if ! nets="$(docker network ls -q --filter "${LABEL}")"; then
			echo "FAILURE: ${node}: docker network ls failed"
			exit 1
		fi
		[ -z "${nets}" ] && return 0
		sleep 2
	done
	return 1
}

wait_swarm_active() {
	for _ in $(seq 1 60); do
		[ "$(docker info --format '{{.Swarm.LocalNodeState}}' 2>/dev/null)" = "active" ] && return 0
		sleep 2
	done
	echo "FAILURE: ${node} did not rejoin the swarm within 120s after the dockerd restart"
	exit 1
}

print_holders() {
	local nets net
	if ! nets="$(docker network ls -q --no-trunc --filter "${LABEL}")"; then
		return 0
	fi
	for net in ${nets}; do
		echo "    ${node}: holders of network ${net} (names and IDs only):"
		if ! docker network inspect --verbose "${net}" \
			--format '      containers: {{range .Containers}}{{.Name}} {{end}}'; then
			echo "      network inspect failed"
		fi
		if ! docker network inspect --verbose "${net}" \
			--format '      services: {{range $id, $svc := .Services}}{{$id}} {{end}}'; then
			echo "      network inspect failed"
		fi
		if [ "${control}" = "true" ] && ! docker service ls -q | xargs -r docker service inspect \
			--format '      service: {{.ID}} {{.Spec.Name}} ns={{index .Spec.Labels "com.docker.stack.namespace"}} nets={{range .Spec.TaskTemplate.Networks}}{{.Target}} {{end}}' |
			awk -v n="${net}" 'index($0, n)'; then
			echo "      service inspect failed"
		fi
	done
}

wait_gone 60 && exit 0

echo "    ${node}: ${STACK_NAME} networks still present after 120s:"
docker network ls --filter "${LABEL}" --format '      {{.ID}} {{.Name}} {{.Driver}} {{.Scope}}'

if ! control="$(docker info --format '{{.Swarm.ControlAvailable}}')"; then
	echo "FAILURE: ${node}: docker info failed"
	exit 1
fi
if [ "${control}" = "true" ]; then
	print_holders
	echo "    ${node}: manager, removing them through the swarm API"
	if ! docker network ls -q --filter "${LABEL}" | xargs -r docker network rm; then
		echo "    ${node}: network rm reported an error, re-checking"
	fi
else
	echo "    ${node}: worker, restarting dockerd to drop the leaked local copy"
	systemctl restart docker
	wait_swarm_active
fi

if ! wait_gone 60; then
	echo "FAILURE: ${node} still holds ${STACK_NAME} networks after cleanup"
	docker network ls --filter "${LABEL}"
	print_holders
	exit 1
fi
echo "    ${node}: ${STACK_NAME} networks gone"
