#!/bin/bash
# nocheck: comments-valid
case "${1:-}" in
routine) age=2 ;;
pressure) age=1 ;;
*)
	echo "usage" >&2
	exit 64
	;;
esac
# container exec in a comment is no command
container exec -u git "${GARBAGE_COLLECTOR_ADDRESS:?}" \
	find /data -mmin "+${age}" -delete
