#!/bin/bash
# Required environment:
#   DEPLOYMENT_MODE           'swarm' or 'compose'
#   BIN_RESOLVE_CONTAINER_ID  swarm task to container id resolver
#   MATOMO_CONTAINER          compose container name
#   MATOMO_STACK              swarm stack name
#   MATOMO_SERVICE_KEY        swarm service key
#   MATOMO_TIMER_HOSTS        names of the hosts that carry this timer, separated by commas
#   MATOMO_OWNER              uid:gid that owns the installation
#   MATOMO_CONSOLE            handed to visit_retention.php beside this script
#   MATOMO_SITE_URL           handed to visit_retention.php
#   MATOMO_VISIT_DAYS         handed to visit_retention.php
#
# Exit codes:
#   0   the reports are made, or skipped because no container of Matomo runs on this node;
#       a Matomo without any running container is skipped with a warning
#   64  DEPLOYMENT_MODE is neither swarm nor compose
#   67  Matomo runs only on swarm nodes without this timer; only the manager can tell
#   *   the resolver or visit_retention.php failed
set -uo pipefail

: "${DEPLOYMENT_MODE:?}" "${BIN_RESOLVE_CONTAINER_ID:?}" "${MATOMO_CONTAINER:?}" "${MATOMO_STACK:?}" "${MATOMO_SERVICE_KEY:?}"
: "${MATOMO_OWNER:?}" "${MATOMO_CONSOLE:?}" "${MATOMO_SITE_URL:?}" "${MATOMO_VISIT_DAYS:?}" "${MATOMO_TIMER_HOSTS:?}"

resolve_address() {
	if [ "${DEPLOYMENT_MODE}" = "swarm" ]; then
		"${BIN_RESOLVE_CONTAINER_ID}" "${MATOMO_STACK}" "${MATOMO_SERVICE_KEY}"
		return
	fi
	local running
	running="$(container ps --quiet --filter "name=^/?${MATOMO_CONTAINER}\$" --filter status=running)" || return 70
	[ -n "${running}" ] || return 65
	printf '%s' "${MATOMO_CONTAINER}"
}

require_a_timer_beside_matomo() {
	local nodes
	nodes="$(container service ps "${MATOMO_STACK}_${MATOMO_SERVICE_KEY}" --filter desired-state=running --format '{{.Node}}')" || return 70
	if ! grep -qxF "${MATOMO_TIMER_HOSTS//,/$'\n'}" <<<"${nodes}"; then
		echo "nobody makes the reports: Matomo runs on ${nodes//$'\n'/,}, this timer on ${MATOMO_TIMER_HOSTS}; add the node to the group of the role" >&2
		return 67
	fi
}

case "${DEPLOYMENT_MODE}" in
swarm | compose) ;;
*)
	echo "DEPLOYMENT_MODE must be swarm or compose, got '${DEPLOYMENT_MODE}'" >&2
	exit 64
	;;
esac

address="$(resolve_address)"
rc=$?
case "${rc}" in
0) ;;
64)
	echo "skipped: no running container of Matomo on this node (exit 64)"
	exit 0
	;;
66)
	require_a_timer_beside_matomo || exit $?
	echo "skipped: the container of Matomo runs on another node (exit 66)"
	exit 0
	;;
65)
	echo "warning: skipped, Matomo has no running container at all (exit 65)" >&2
	exit 0
	;;
*)
	echo "container resolution failed (exit ${rc})" >&2
	exit "${rc}"
	;;
esac

export MATOMO_RETENTION_MODE=reports
exec container exec -i --user "${MATOMO_OWNER}" \
	-e MATOMO_CONSOLE -e MATOMO_SITE_URL -e MATOMO_VISIT_DAYS -e MATOMO_RETENTION_MODE \
	"${address}" php <"$(dirname "$0")/visit_retention.php"
