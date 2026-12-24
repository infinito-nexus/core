#!/usr/bin/env bash
# Param: SINCE - Unix time the pass started on the stack host clock
# Param: SERVICE - the audit target's adapter: compose container or swarm service
# Param: SWARM - true | false
# Param: CONSUMER - the consumer one audit record since SINCE must name, matched as the adapter's compact JSON literal
# Param: BUDGET - seconds to wait for that record to reach the log
set -euo pipefail

: "${SINCE:?SINCE env var is required}"
: "${SERVICE:?SERVICE env var is required}"
: "${SWARM:?SWARM env var is required}"
: "${CONSUMER:?CONSUMER env var is required}"
: "${BUDGET:?BUDGET env var is required}"

SLEEP_SECONDS=5

if [ "${SWARM}" = "true" ]; then
	log=(container service logs --raw --since "${SINCE}" "${SERVICE}")
else
	log=(container logs --since "${SINCE}" "${SERVICE}")
fi

needle="\"consumer\":\"${CONSUMER}\""
out=""
remaining="${BUDGET}"

while [ "${remaining}" -gt 0 ]; do
	if text="$(timeout "${remaining}" "${log[@]}" 2>&1)" && grep -qF -- "${needle}" <<<"${text}"; then
		echo "OK ${SERVICE} audited a tool call of ${CONSUMER} since ${SINCE}"
		exit 0
	fi
	out="${text:-${out}}"
	remaining=$((BUDGET - SECONDS))
	[ "${remaining}" -gt 0 ] || break
	sleep "$((remaining < SLEEP_SECONDS ? remaining : SLEEP_SECONDS))"
	remaining=$((BUDGET - SECONDS))
done

echo "no audit record of ${SERVICE} since ${SINCE} names ${CONSUMER}; last log read: $(tail -n 3 <<<"${out}")" >&2
exit 1
