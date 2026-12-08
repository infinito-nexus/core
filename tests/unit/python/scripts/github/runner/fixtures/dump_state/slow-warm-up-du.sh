#!/usr/bin/env bash
if [ "$1" = -xs ]; then
	printf "%s\n" "$2" >>"${STUB_WARM_LOG}"
	sleep "${STUB_SLOW_S}"
fi
PATH="${STUB_REAL_PATH}" exec du "$@"
