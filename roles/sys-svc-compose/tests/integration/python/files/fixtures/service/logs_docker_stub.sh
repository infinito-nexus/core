#!/usr/bin/env bash
if [ "$1 $2" = "service logs" ]; then
	printf '%s\n' "${STUB_LOG_LINE}"
	exit 0
fi
exec "$(dirname "$0")/docker-base" "$@"
