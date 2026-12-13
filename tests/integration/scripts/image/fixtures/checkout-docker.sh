#!/usr/bin/env bash
printf '%s\n' "$*" >>"${STUB_LOG}"
case "$1 $2" in
"image inspect")
	[ -n "${STUB_PARENT_ID:-}" ] || exit 1
	printf '%s\n' "${STUB_PARENT_ID}"
	;;
"builder prune")
	[ "$3" = "--help" ] && printf '      --max-used-space bytes\n'
	;;
"image ls")
	printf '%s' "${STUB_IMAGES:-}"
	;;
"ps -a")
	printf '%s' "${STUB_CONTAINER_IMAGES:-}"
	;;
esac
if [ "$1" = "build" ]; then
	for last; do :; done
	find "${last}" -type f -printf '%P %s\n' | LC_ALL=C sort >"${STUB_CONTEXT}"
fi
exit 0
