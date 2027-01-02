#!/bin/bash
# Required environment:
#   DEPLOYMENT_MODE  'swarm' or 'compose'
#
# Required in swarm mode, where the service runs visit_retention.php on any node that has room:
#   MATOMO_REPORTS_SERVICE        name of the swarm service, which rests at no replica
#   MATOMO_REPORTS_START_SECONDS  seconds its task may take until it runs
#   MATOMO_REPORTS_POLL_SECONDS   seconds between two looks at the task
#
# Required in compose mode, where the program runs in the container of Matomo:
#   MATOMO_CONTAINER          container name
#   MATOMO_RETENTION_PROGRAM  path of visit_retention.php on this host
#   MATOMO_OWNER              uid:gid that owns the installation
#   MATOMO_CONSOLE            handed to visit_retention.php
#   MATOMO_SITE_URL           handed to visit_retention.php
#   MATOMO_VISIT_DAYS         handed to visit_retention.php
#
# Exit codes:
#   0   the reports are made, or compose mode found no running Matomo and warned
#   64  DEPLOYMENT_MODE is neither swarm nor compose
#   69  the task of the swarm service did not start in time
#   70  the container engine did not answer
#   *   visit_retention.php failed
set -uo pipefail

tasks() {
	container service ps --no-trunc --format '{{.ID}} {{.CurrentState}} {{.Error}}' "${MATOMO_REPORTS_SERVICE}"
}

make_reports_in_swarm() {
	: "${MATOMO_REPORTS_SERVICE:?}" "${MATOMO_REPORTS_START_SECONDS:?}" "${MATOMO_REPORTS_POLL_SECONDS:?}"
	local earlier since deadline listed task state
	earlier="$(tasks | cut -d ' ' -f 1)" || return 70
	since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
	deadline=$((SECONDS + MATOMO_REPORTS_START_SECONDS))
	trap 'container service update --detach --replicas 0 "${MATOMO_REPORTS_SERVICE}" >/dev/null' EXIT
	container service update --detach --force --replicas 1 "${MATOMO_REPORTS_SERVICE}" >/dev/null || return 70
	while true; do
		listed="$(tasks)" || return 70
		task="$(awk 'NR == FNR { old[$1]; next } !($1 in old) { print; exit }' <(echo "${earlier}") <(echo "${listed}"))"
		state="$(cut -d ' ' -f 2 <<<"${task}")"
		case "${state}" in
		Complete | Failed | Rejected | Shutdown | Orphaned | Remove) break ;;
		Running) ;;
		*)
			if ((SECONDS >= deadline)); then
				echo "the reports did not start within ${MATOMO_REPORTS_START_SECONDS} seconds: ${task#* }" >&2
				return 69
			fi
			;;
		esac
		sleep "${MATOMO_REPORTS_POLL_SECONDS}"
	done
	container service logs --raw --since "${since}" "${MATOMO_REPORTS_SERVICE}"
	[ "${state}" = Complete ] || {
		echo "the reports are not made: ${task#* }" >&2
		return 1
	}
}

make_reports_in_compose() {
	: "${MATOMO_CONTAINER:?}" "${MATOMO_RETENTION_PROGRAM:?}" "${MATOMO_OWNER:?}" "${MATOMO_CONSOLE:?}" "${MATOMO_SITE_URL:?}" "${MATOMO_VISIT_DAYS:?}"
	local running
	running="$(container ps --quiet --filter "name=^/?${MATOMO_CONTAINER}\$" --filter status=running)" || return 70
	[ -n "${running}" ] || {
		echo "warning: skipped, Matomo has no running container" >&2
		return 0
	}
	export MATOMO_RETENTION_MODE=reports
	container exec -i --user "${MATOMO_OWNER}" \
		-e MATOMO_CONSOLE -e MATOMO_SITE_URL -e MATOMO_VISIT_DAYS -e MATOMO_RETENTION_MODE \
		"${MATOMO_CONTAINER}" php <"${MATOMO_RETENTION_PROGRAM}"
}

case "${DEPLOYMENT_MODE:?}" in
swarm) make_reports_in_swarm ;;
compose) make_reports_in_compose ;;
*)
	echo "DEPLOYMENT_MODE must be swarm or compose, got '${DEPLOYMENT_MODE}'" >&2
	exit 64
	;;
esac
