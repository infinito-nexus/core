#!/usr/bin/env bash
# Param PROJECT: compose project to look at.
# Param STEADY_SECONDS: seconds a restarted container has to stay up before it counts as steady.
# Param CALL_TIMEOUT: seconds one docker call may take.
# Param UP_FAILED: true after a failed `compose up`; the verdict is final then and names every container that ended with an error or could not be started.
# Exit 0 when no container fails, 1 when a failing one may still recover, 2 when it cannot.
set -euo pipefail

: "${PROJECT:?PROJECT env var is required}"
: "${STEADY_SECONDS:?STEADY_SECONDS env var is required}"
: "${CALL_TIMEOUT:?CALL_TIMEOUT env var is required}"
: "${UP_FAILED:?UP_FAILED env var is required}"

STATE_FORMAT='{{.ID}} {{.Name}} {{.State.Status}} {{.State.ExitCode}} {{.RestartCount}} {{with .State.Health}}{{.Status}}{{else}}none{{end}} {{.State.StartedAt}}'

steady() {
	local since
	since="$(date -d "$1" +%s)" || return 1
	[ "$(($(date +%s) - since))" -ge "${STEADY_SECONDS}" ]
}

up_failed=0
if [ "${UP_FAILED,,}" = "true" ]; then
	echo "not ready: compose up failed for ${PROJECT}" >&2
	up_failed=1
fi

if ! ids="$(timeout "${CALL_TIMEOUT}" container ps -a --no-trunc --filter "label=com.docker.compose.project=${PROJECT}" --format '{{.ID}}')"; then
	echo "not ready: the containers of ${PROJECT} are not readable" >&2
	exit "$((up_failed + 1))"
fi

states=""
if [ -n "${ids}" ]; then
	mapfile -t containers <<<"${ids}"
	if ! states="$(timeout "${CALL_TIMEOUT}" container inspect --type container --format "${STATE_FORMAT}" "${containers[@]}")"; then
		echo "not ready: a container of ${PROJECT} is not readable" >&2
		exit "$((up_failed + 1))"
	fi
fi

verdict="$((up_failed * 2))"
targets=""

while read -r id name status code restarts health started; do
	[ -n "${id}" ] || continue
	reason=""
	final=1
	case "${status}" in
	restarting) reason="restarts after exit code ${code}" ;;
	running)
		if [ "${health}" = "unhealthy" ]; then
			reason="is unhealthy"
		elif [ "${restarts}" -gt 0 ] && ! steady "${started}"; then
			reason="restarted ${restarts} times and is up for less than ${STEADY_SECONDS} seconds"
		fi
		;;
	created)
		if [ "${code}" -ne 0 ]; then
			reason="could not be started, exit code ${code}"
			final=2
		fi
		;;
	exited | dead)
		if [ "${code}" -ne 0 ] && { [ "${restarts}" -gt 0 ] || [ "${up_failed}" -eq 1 ]; }; then
			reason="ended with exit code ${code} after ${restarts} restarts"
			final=2
		fi
		;;
	esac
	[ -n "${reason}" ] || continue
	echo "not ready: ${name#/} ${reason}" >&2
	targets="${targets} id=${id}"
	[ "${verdict}" -ge "${final}" ] || verdict="${final}"
done <<<"${states}"

[ -z "${targets}" ] || echo "diagnose:${targets}" >&2
exit "${verdict}"
