#!/usr/bin/env bash
printf '%s\n' "$*" >>"${STUB_LOG}"
if [ "$1 $2" = "image inspect" ]; then
	exit 1
fi
if [ "$1 $2 $3" = "builder prune --help" ]; then
	printf '      --max-used-space bytes   Maximum amount of disk space allowed to keep for cache\n'
fi
