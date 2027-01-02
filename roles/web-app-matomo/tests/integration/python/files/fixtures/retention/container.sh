#!/bin/sh
# Environment:
#   STUB_ROOT     folder that receives user, address, command, environment and program of an exec
#   STUB_RUNNING  name of the one compose container that runs
#   STUB_SERVICE  stack and service key, with a space between, of the one swarm service that runs
#   STUB_NODES    nodes its tasks run on, separated by blanks
# Files in STUB_ROOT that steer an exec: answer, what the program prints; exit, its exit code
set -eu

if [ "$1" = ps ]; then
	for word in "$@"; do
		if [ "$word" = "name=^/?${STUB_RUNNING:-}\$" ]; then echo "id-of-${STUB_RUNNING}"; fi
	done
	exit 0
fi

if [ "$1 $2" = "service ps" ]; then
	[ "$3" = "$(printf '%s' "${STUB_SERVICE:-}" | tr ' ' _)" ] || exit 1
	printf '%s\n' "${STUB_NODES:-}" | tr ' ' '\n'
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
