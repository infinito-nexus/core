#!/bin/sh
set -eu

printf '%s\n' "$*" >>"${STUB_ROOT}/calls"
options="$(cat "${STUB_ROOT}/options")"

if [ "${options}" = missing ]; then
	echo "Error response from daemon: get $3: no such volume" >&2
	exit 1
fi
mountpoint="${STUB_ROOT}/volume"
if [ "${options}" != null ]; then
	mountpoint="${STUB_ROOT}/unmounted"
fi
printf '[{"Name": "%s", "Mountpoint": "%s", "Options": %s}]\n' "$3" "${mountpoint}" "${options}"
