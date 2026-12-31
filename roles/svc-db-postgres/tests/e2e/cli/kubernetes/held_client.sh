#!/bin/sh
# Param: MODE - next: sends its next request once SIGNAL_FILE exists; waiting: waits for an answer all the time; arriving: opens one connection after the other until SIGNAL_FILE exists and names the start and the end of the longest wait
# Param: RUN_ID - unique id of this client; its row carries it
# Param: WAIT_S - seconds the answer takes in the mode waiting
# Param: SIGNAL_FILE - path another process creates to ask for the next request
# Param: SECRET_FILE - shell env file with HOST, PORT, USER, PASSWORD and DATABASE
# Param: STATEMENTS - folder with the SQL files of this client
set -u

: "${MODE:?}" "${RUN_ID:?}" "${WAIT_S:?}" "${SIGNAL_FILE:?}" "${SECRET_FILE:?}" "${STATEMENTS:?}"
# shellcheck source=/dev/null
. "${SECRET_FILE}"
PGPASSWORD="${PASSWORD:?}"
export PGPASSWORD

stamp() {
	echo "$1 $(date +%s%3N)"
}

session() {
	psql "host=${HOST} port=${PORT} user=${USER} dbname=${DATABASE} keepalives=0 tcp_user_timeout=0" \
		-qAt -v ON_ERROR_STOP=1 -v "run=${RUN_ID}" -v "wait_seconds=${WAIT_S}" 2>&1
}

send() {
	session <"${STATEMENTS}/$1.sql"
}

requests() {
	cat "${STATEMENTS}/open.sql"
	case "${MODE}" in
	next)
		until [ -e "${SIGNAL_FILE}" ]; do sleep 0.2; done
		stamp asked >&2
		;;
	waiting) cat "${STATEMENTS}/wait.sql" ;;
	esac
	cat "${STATEMENTS}/answered.sql"
}

arrivals() {
	most=-1
	until [ -e "${SIGNAL_FILE}" ]; do
		began="$(date +%s%3N)"
		until send nothing; do sleep 0.2; done
		ended="$(date +%s%3N)"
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
