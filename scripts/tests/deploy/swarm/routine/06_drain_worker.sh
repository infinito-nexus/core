#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "${SCRIPT_DIR}/../utils/_context.sh"

skip_if_no_swarm_service
skip_chaos_if_manager_pinned

[ -n "${INITIAL_NODE}" ] || {
	echo "INITIAL_NODE not set"
	exit 1
}

# Param: $1 node to stage on, $2 image reference
stage_image() {
	docker exec "$1" docker image inspect "$2" >/dev/null 2>&1 && return 0
	docker exec "$1" docker pull --quiet "$2" >/dev/null 2>&1 && return 0
	docker exec "${INITIAL_NODE}" docker save "$2" |
		docker exec -i "$1" docker load >/dev/null
}

IMAGE=$(docker exec "${MGR}" docker service inspect \
	--format '{{.Spec.TaskTemplate.ContainerSpec.Image}}' "${SERVICE_NAME}")
echo "==> Staging ${IMAGE} on the nodes ${ENTITY} can move to"
# shellcheck disable=SC2086  # the lab node lists are space-separated words
for node in ${SWARM_LAB_MANAGERS} ${SWARM_LAB_WORKERS}; do
	[ "${node}" != "${INITIAL_NODE}" ] || continue
	echo "    -> ${node}"
	stage_image "${node}" "${IMAGE}"
done

# Param: $1 availability, $2 node
set_availability() {
	local _try _err
	for _try in 1 2 3 4 5; do
		if _err="$(docker exec "${MGR}" docker node update --availability "$1" "$2" 2>&1)"; then
			return 0
		fi
		case "${_err}" in
		*"update out of sequence"*) sleep 2 ;;
		*)
			echo "FAILURE: could not set ${2} to ${1}: ${_err}"
			exit 1
			;;
		esac
	done
	echo "FAILURE: could not set ${2} to ${1} after ${_try} tries: ${_err}"
	exit 1
}

set_availability drain "${INITIAL_NODE}"

NEW_NODE=""
for i in $(seq 1 "${RESCHED_TIMEOUT}"); do
	NEW_NODE=$(docker exec "${MGR}" docker service ps \
		--filter desired-state=running \
		--format '{{.Node}}' "${SERVICE_NAME}" | head -1)
	if [ -n "${NEW_NODE}" ] && [ "${NEW_NODE}" != "${INITIAL_NODE}" ]; then
		echo "Rescheduled from ${INITIAL_NODE} to ${NEW_NODE} after ${i}s"
		echo "NEW_NODE=${NEW_NODE}" >>"${SWARM_DRILL_ENV:?SWARM_DRILL_ENV is required (exported by routine/00_one.sh)}"
		set_availability active "${INITIAL_NODE}"
		echo "${INITIAL_NODE} is active again"
		exit 0
	fi
	sleep 1
done

echo "FAILURE: ${ENTITY} did not migrate from ${INITIAL_NODE}"
docker exec "${MGR}" docker service ps "${SERVICE_NAME}"
exit 1
