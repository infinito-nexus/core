#!/usr/bin/env bash
calls="$(dirname "$0")/calls"
n=$(( $(cat "${calls}" 2>/dev/null || echo 0) + 1 ))
echo "${n}" > "${calls}"
printf 'call %s: %s\n' "${n}" "$*" >&2
if [ "${n}" -eq 1 ]; then
	printf 000
	exit 28
fi
printf 200
