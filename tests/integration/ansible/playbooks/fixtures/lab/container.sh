#!/bin/sh
# Env: STAND_IN_USER STAND_IN_INPUT STAND_IN_VARIABLE STAND_IN_RUNNING STAND_IN_LOGS STAND_IN_STATE
case "$1" in
exec)
	case "$2" in
	-i)
		shift 3
		[ -n "${STAND_IN_INPUT}" ] || exec "$@" </dev/null
		exec "$@"
		;;
	-e)
		variable="${STAND_IN_VARIABLE:-$3}"
		shift 4
		exec env "${variable}" "$@"
		;;
	esac
	shift 2
	[ "$*" = "id -u" ] && echo "${STAND_IN_USER}"
	exit 0
	;;
inspect) echo "${STAND_IN_RUNNING}" ;;
logs) exit "${STAND_IN_LOGS}" ;;
restart) touch "${STAND_IN_STATE}/restarted" ;;
esac
