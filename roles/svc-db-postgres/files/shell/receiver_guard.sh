#!/bin/sh
# Param: CONNECT_SECONDS - how long the receiver of a replica may wait until its writer answers
# Param: INTERVAL_SECONDS - pause between two looks at the receiver
# Param: STATEMENT_FILE - SQL that finds a receiver which waits longer
# Param: PROGRAM_FILE - program the server gives its number to
set -u

: "${CONNECT_SECONDS:?}" "${INTERVAL_SECONDS:?}" "${STATEMENT_FILE:?}" "${PROGRAM_FILE:?}"
trap 'exit 0' TERM INT
program="$(cat "${PROGRAM_FILE}")" || exit 1

while :; do
	psql --no-psqlrc --quiet --set="connect_seconds=${CONNECT_SECONDS}" --set="program=${program}" --file="${STATEMENT_FILE}"
	sleep "${INTERVAL_SECONDS}" &
	wait "$!"
done
