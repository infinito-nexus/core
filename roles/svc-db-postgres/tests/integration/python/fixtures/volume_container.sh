#!/bin/sh
set -eu

printf '%s\n' "$*" >>"${STUB_ROOT}/calls"

if [ "$1 $2" != "volume inspect" ]; then
	echo "volume_container.sh: unexpected call: $*" >&2
	exit 64
fi

while [ "$#" -gt 1 ]; do
	shift
done

if [ ! -d "${STUB_ROOT}/volumes/$1" ]; then
	echo "Error response from daemon: get $1: no such volume" >&2
	exit 1
fi
printf '%s\n' "${STUB_ROOT}/volumes/$1"
