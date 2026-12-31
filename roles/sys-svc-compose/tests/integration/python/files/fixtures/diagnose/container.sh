#!/usr/bin/env bash
answer() {
	[ -n "$2" ] && {
		printf '%s\n' "$2"
		exit 1
	}
	printf '%s' "$1"
	exit 0
}

case "$1 $2 $3" in
"service ps "*) answer "${FAKE_TASKS}" "${FAKE_TASKS_ERROR}" ;;
"inspect --type task") answer "${FAKE_EXITS}" "${FAKE_EXITS_ERROR}" ;;
"ps -a "*)
	case "$*" in
	*"--filter ${FAKE_FILTER} "*) answer "${FAKE_IDS}" "${FAKE_PS_ERROR}" ;;
	esac
	;;
"inspect --type container")
	case "$*" in
	*"failed health probe"*) answer "${FAKE_PROBES}" "" ;;
	*) answer "${FAKE_STATES}" "" ;;
	esac
	;;
esac
