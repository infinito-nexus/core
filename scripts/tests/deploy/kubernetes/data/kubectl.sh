#!/usr/bin/env bash
# Param:
#   --kubeconfig <server>   optional, first: the server that answers; without it the first one of the lab
#   SWARM_LAB_MANAGERS      control servers of the lab
set -euo pipefail

server="${SWARM_LAB_MANAGERS%% *}"
if [ "${1:-}" = "--kubeconfig" ]; then
	server="$2"
	shift 2
fi
exec docker exec -i "${server}" k3s kubectl "$@"
