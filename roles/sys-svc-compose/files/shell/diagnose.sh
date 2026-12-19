#!/usr/bin/env bash
# shellcheck shell=bash
# Environment:
#   LOG_LINES         lines per service, from diagnose.env next to the script
#   DOCKER_TIMEOUT_S  seconds each docker service call may take, from diagnose.env next to the script
# Args:
#   $1  the command:
#         service-logs <service>  the last LOG_LINES lines of every task container of a swarm service, from journald
#                                 where the containers log there, otherwise through docker service logs
# Exit codes:
#   0   the lines were printed
#   1   neither journald nor docker service logs answered; the reason is printed
#   64  unknown command or missing argument

set -euo pipefail

# shellcheck source=/dev/null
. "$(dirname "$(realpath "$0")")/diagnose.env"
: "${LOG_LINES:?LOG_LINES must be set in diagnose.env}"
: "${DOCKER_TIMEOUT_S:?DOCKER_TIMEOUT_S must be set in diagnose.env}"

service_logs() {
	local svc="$1" names journal logs
	local -a matches=()
	if ! names="$(timeout "${DOCKER_TIMEOUT_S}" docker service ps --no-trunc --format '{{.Name}}.{{.ID}}' "${svc}" 2>/dev/null)"; then
		names=""
	fi
	while IFS= read -r name; do
		[[ -n "${name}" ]] && matches+=("CONTAINER_NAME=${name}")
	done <<<"${names}"
	if [[ "${#matches[@]}" -gt 0 ]] && command -v journalctl >/dev/null &&
		journal="$(journalctl --no-pager --output=short-iso --lines="${LOG_LINES}" "${matches[@]}" 2>/dev/null)" &&
		[[ -n "${journal}" ]]; then
		printf '  last %s journald lines of %s:\n' "${LOG_LINES}" "${svc}"
		printf '%s\n' "${journal}" | sed 's/^/    /'
		return 0
	fi
	if ! logs="$(timeout "${DOCKER_TIMEOUT_S}" docker service logs --no-trunc --timestamps --tail "${LOG_LINES}" "${svc}" 2>&1)"; then
		printf '  %s: docker service logs failed: %s\n' "${svc}" "${logs}"
		return 1
	fi
	[[ -n "${logs}" ]] || return 0
	printf '  last %s log lines of %s:\n' "${LOG_LINES}" "${svc}"
	printf '%s\n' "${logs}" | sed 's/^/    /'
}

case "${1-}" in
service-logs)
	[[ -n "${2-}" ]] || {
		echo "usage: $0 service-logs <service>" >&2
		exit 64
	}
	service_logs "$2"
	;;
*)
	echo "usage: $0 service-logs <service>" >&2
	exit 64
	;;
esac
