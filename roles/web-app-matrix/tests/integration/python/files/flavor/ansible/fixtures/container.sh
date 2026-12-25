#!/bin/sh
case "$1 $2" in
"volume ls")
	[ -z "$STUB_FAIL_LISTING" ] || exit 1
	name="${5#name=^}"
	name="${name%\$}"
	[ ! -d "$STUB_VOLUMES/$name" ] || echo "$name"
	;;
"volume inspect")
	[ -d "$STUB_VOLUMES/$5" ] || exit 1
	echo "$STUB_VOLUMES/$5"
	;;
"volume create")
	mkdir -p "$STUB_VOLUMES/$3"
	echo "$3"
	;;
"ps -q") printf '%s\n' "$STUB_RUNNING" | grep -E "${4#name=}" ;;
"restart "*)
	marker=gone
	[ ! -f "$STUB_MARKER" ] || marker=there
	echo "restart $2, marker $marker" >>"$STUB_LOG"
	;;
*) exit 1 ;;
esac
