#!/bin/sh
# Env: STAND_IN_USER STAND_IN_COPIES STAND_IN_INPUT STAND_IN_VARIABLE STAND_IN_RUNNING STAND_IN_LOGS STAND_IN_STATE
each() {
	for _ in $(seq "${STAND_IN_COPIES}"); do
		"$@"
	done
}

hand() {
	given="$1"
	shift
	printf '%s\n' "${given}" | "$@"
}

case "$1" in
exec)
	case "$2" in
	-i)
		shift 3
		each hand "$([ -z "${STAND_IN_INPUT}" ] || cat)" "$@"
		exit 0
		;;
	-e)
		variable="${STAND_IN_VARIABLE:-$3}"
		shift 4
		each env "${variable}" "$@"
		exit 0
		;;
	esac
	shift 2
	[ "$*" = "id -u" ] && echo "${STAND_IN_USER}" | tr ' ' '\n'
	exit 0
	;;
inspect) echo "${STAND_IN_RUNNING}" ;;
logs) exit "${STAND_IN_LOGS}" ;;
restart) touch "${STAND_IN_STATE}/restarted" ;;
esac
