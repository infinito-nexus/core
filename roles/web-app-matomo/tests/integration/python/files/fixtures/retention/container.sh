#!/bin/sh
# Environment:
#   STUB_ROOT     folder that receives user, address, command, environment and program of an exec
#   STUB_RUNNING  name of the one compose container that runs
#   STUB_SERVICE  name of the one swarm service
#   STUB_TASK     state and error of the task an update starts
# Files in STUB_ROOT that steer an exec: answer, what the program prints; exit, its exit code
# File in STUB_ROOT an update of the service writes: update, its arguments
set -eu

if [ "$1" = ps ]; then
	for word in "$@"; do
		if [ "$word" = "name=^/?${STUB_RUNNING:-}\$" ]; then echo "id-of-${STUB_RUNNING}"; fi
	done
	exit 0
fi

if [ "$1" = service ]; then
	for last in "$@"; do :; done
	[ "${last}" = "${STUB_SERVICE:-}" ] || exit 1
	case "$2" in
	ps)
		if [ -e "${STUB_ROOT}/update" ]; then echo "task-new ${STUB_TASK}"; fi
		echo "task-old Complete 1 day ago"
		;;
	update) printf '%s\n' "$*" >>"${STUB_ROOT}/update" ;;
	logs) cat "${STUB_ROOT}/answer" ;;
	*) exit 1 ;;
	esac
	exit 0
fi

[ "$1" = exec ]
shift
: >"${STUB_ROOT}/environment"
while true; do
	case "$1" in
	-i) ;;
	--user)
		shift
		printf '%s' "$1" >"${STUB_ROOT}/user"
		;;
	-e)
		shift
		printf '%s=%s\n' "$1" "$(printenv "$1")" >>"${STUB_ROOT}/environment"
		;;
	*) break ;;
	esac
	shift
done
printf '%s' "$1" >"${STUB_ROOT}/address"
shift
printf '%s' "$*" >"${STUB_ROOT}/command"
cat >"${STUB_ROOT}/program"
cat "${STUB_ROOT}/answer"
exit "$(cat "${STUB_ROOT}/exit")"
