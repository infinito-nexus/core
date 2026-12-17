#!/usr/bin/env bash
# Arguments:
#   $1 STACK_NAME  stack whose overlay networks other stacks may join
# Output:
#   one namespace per line of every other stack with a service on one of
#   STACK_NAME's networks
set -euo pipefail

STACK_NAME="${1:?usage: 04_stack/consumers.sh STACK_NAME}"

nets="$(docker network ls -q --no-trunc --filter "label=com.docker.stack.namespace=${STACK_NAME}")"
[ -n "${nets}" ] || exit 0

docker service ls -q |
	xargs -r docker service inspect \
		--format '{{index .Spec.Labels "com.docker.stack.namespace"}} {{range .Spec.TaskTemplate.Networks}}{{.Target}} {{end}}' |
	awk -F '[ ]' -v own="${STACK_NAME}" -v nets="${nets}" '
		BEGIN { split(nets, list, "\n"); for (i in list) owned[list[i]] = 1 }
		$1 != "" && $1 != own { for (i = 2; i <= NF; i++) if ($i in owned) { print $1; next } }
	' |
	sort -u
