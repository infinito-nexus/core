#!/bin/sh
case "$1" in
fakehost) ;;
*)
	shift
	exec "$0" "$@"
	;;
esac
shift
export PATH="${WRAPPER_BIN}:${PATH}"
SSH_ORIGINAL_COMMAND="$*" exec sh "${WRAPPER}"
