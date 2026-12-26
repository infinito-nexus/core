#!/bin/sh
# shellcheck disable=SC3067
set -eu
while [ "$#" -gt 0 ]; do
	mark="$2/.infinito-filling"
	held=$(ls -A "$2")
	if [ -z "$held" ] || [ "$held" = lost+found ]; then
		: >"$mark"
		[ -O "$mark" ] || {
			rm "$mark"
			echo "the volume at $1 does not keep the owner of a file" >&2
			exit 1
		}
	elif [ ! -f "$mark" ] || [ -L "$mark" ] || [ ! -O "$mark" ]; then
		shift 2
		continue
	fi
	if [ -d "$1" ]; then
		cp -Rf "$1/." "$2/"
	fi
	sync -f "$2" 2>/dev/null || sync
	rm "$mark"
	shift 2
done
