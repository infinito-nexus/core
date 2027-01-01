#!/usr/bin/env bash
# Runs on the runner, not in a node: waits on every swarm node of the lab until
# the overlay networks of a removed stack are gone.
#
# Arguments:
#   $1 STACK_NAME   the removed stack
#   $2 BKP_IN_NODE  directory of the drill routines inside a node
set -euo pipefail

STACK_NAME="${1:?usage: 04_stack/nodes_net_gone.sh STACK_NAME BKP_IN_NODE}"
BKP_IN_NODE="${2:?usage: 04_stack/nodes_net_gone.sh STACK_NAME BKP_IN_NODE}"

# shellcheck source=scripts/tests/deploy/swarm/utils/topology/base.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../utils/topology/base.sh"

# shellcheck disable=SC2086  # the lab node lists are space-separated words
for node in ${SWARM_LAB_WORKERS} ${SWARM_LAB_MANAGERS}; do
	docker exec "${node}" bash "${BKP_IN_NODE}/04_stack/net_gone.sh" "${STACK_NAME}"
done
