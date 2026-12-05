#!/bin/bash
case "${1:-}" in
routine) age=2 ;;
pressure) age=1 ;;
*)
	echo "usage" >&2
	exit 64
	;;
esac
container exec -u git "${GARBAGE_COLLECTOR_ADDRESS:?}" timeout "${GARBAGE_COLLECTOR_APP_TIMEOUT:?}" \
	find /data -mmin "+${age}" -delete
