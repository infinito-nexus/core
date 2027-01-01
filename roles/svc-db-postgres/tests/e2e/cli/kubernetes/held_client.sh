#!/bin/sh
# Param: MODE - next: sends its next request once SIGNAL_FILE exists; waiting: waits for an answer all the time; arriving: opens one connection after the other until SIGNAL_FILE exists and names the start and the end of the longest wait
# Param: RUN_ID - unique id of this client; its row carries it
# Param: WAIT_S - seconds the answer takes in the mode waiting
# Param: SIGNAL_FILE - path another process creates to ask for the next request
# Param: SECRET_FILE - shell env file with HOST, PORT, USER, PASSWORD and DATABASE
# Param: STATEMENTS - folder with session.sh of the engine, which brings now_ms, statement, session and send, and with the files it reads
set -u

: "${MODE:?}" "${RUN_ID:?}" "${WAIT_S:?}" "${SIGNAL_FILE:?}" "${SECRET_FILE:?}" "${STATEMENTS:?}"
# shellcheck source=/dev/null
. "${SECRET_FILE}"
# shellcheck source=/dev/null
. "${STATEMENTS}/session.sh"

stamp() {
	echo "$1 $(now_ms)"
}

requests() {
	statement open
	case "${MODE}" in
	next)
		until [ -e "${SIGNAL_FILE}" ]; do sleep 0.2; done
		stamp asked >&2
		;;
	waiting) statement wait ;;
	esac
	statement answered
}

arrivals() {
	most=-1
	until [ -e "${SIGNAL_FILE}" ]; do
		began="$(now_ms)"
		until send nothing; do sleep 0.2; done
		ended="$(now_ms)"
		if [ "$((ended - began))" -gt "${most}" ]; then
			most="$((ended - began))"
			from="${began}"
			to="${ended}"
		fi
	done
	echo "closed ${from}"
	echo "works ${to}"
}

until send nothing; do sleep 1; done
if [ "${MODE}" = arriving ]; then
	stamp open
	arrivals &
	until [ -e "${SIGNAL_FILE}" ]; do sleep 0.2; done
	stamp asked
	wait
	exec sleep infinity
fi
requests | session | while read -r word; do
	case "${word}" in
	open | answered) stamp "${word}" ;;
	esac
done
stamp closed
stamp try
until send write; do
	sleep 1
	stamp try
done
stamp works
exec sleep infinity
