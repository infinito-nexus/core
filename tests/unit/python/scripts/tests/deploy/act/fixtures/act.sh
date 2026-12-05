#!/usr/bin/env bash
printf '%s\0' "$@" >"${STUB_LOG}"
while [ "$#" -gt 0 ]; do
	if [ "$1" = -W ]; then cp "$2" "${STUB_WORKFLOW}"; fi
	shift
done
