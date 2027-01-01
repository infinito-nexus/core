#!/usr/bin/env bash
# Param: [--header LINE] - one request header
# Param: URL             - http://HOST:PORT/PATH
set -euo pipefail

header=""
if [ "${1:-}" = "--header" ]; then
	header="${2:?}"
	shift 2
fi

address="${1:?}"
address="${address#http://}"
authority="${address%%/*}"

exec 3<>"/dev/tcp/${authority%:*}/${authority##*:}"
printf 'GET /%s HTTP/1.0\r\nHost: %s\r\n' "${address#*/}" "${authority}" >&3
if [ -n "${header}" ]; then
	printf '%s\r\n' "${header}" >&3
fi
printf '\r\n' >&3

IFS= read -r -t 30 status <&3
while IFS= read -r -t 30 line <&3 && [ "${line}" != $'\r' ]; do
	:
done
timeout 30 cat <&3

if [[ "${status}" != *" 200 "* ]]; then
	echo "${status%$'\r'}" >&2
	exit 1
fi
