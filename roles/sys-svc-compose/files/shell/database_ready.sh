#!/usr/bin/env bash
# Param: CONTAINER  the container of the database
# Param: SWITCH_SECONDS  how long the server may take until it is healthy
# Exit: 0 healthy; 1 still not healthy at the limit; 2 unhealthy, stopped, restarted, gone or without a health check
set -euo pipefail

: "${CONTAINER:?CONTAINER must name the container of the database}"
: "${SWITCH_SECONDS:?SWITCH_SECONDS must limit the wait for the database}"

give_up() {
	printf 'The database %s %s. Its log says why: container logs %s\n' "${CONTAINER}" "$2" "${CONTAINER}" >&2
	exit "$1"
}

started="$(date +%s)"
restarts_before=""
while true; do
	if answer="$(timeout 15 container inspect --type container --format '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.RestartCount}}' "${CONTAINER}" 2>&1)"; then
		read -r status health restarts <<<"$(tail -n 1 <<<"${answer}")"
		state="${status}, health ${health}"
		waited="$(($(date +%s) - started))"
		if [[ "${status} ${health}" == "running healthy" ]]; then
			printf 'The database %s is healthy after %s seconds\n' "${CONTAINER}" "${waited}"
			exit 0
		fi
		: "${restarts_before:=${restarts}}"
		[[ "${restarts}" == "${restarts_before}" ]] || give_up 2 "restarted while it was starting"
		case "${status} ${health}" in
		"exited "* | "dead "* | "removing "* | "restarting "*) give_up 2 "stopped while it was starting: ${state}" ;;
		*" unhealthy") give_up 2 "is unhealthy" ;;
		"running none") give_up 2 "has no health check" ;;
		esac
	else
		case "${answer,,}" in
		*"no such container"* | *"no such object"*) give_up 2 "is gone" ;;
		esac
		state="no answer from the container engine: ${answer}"
		waited="$(($(date +%s) - started))"
	fi
	((waited < SWITCH_SECONDS)) || give_up 1 "is not healthy after ${waited} seconds: ${state}"
	sleep 2
done
