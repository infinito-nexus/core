#!/usr/bin/env bash
set -euo pipefail
printf '%s\0' "$@" >"${STUB_LOG}"
printf 'act\n' >>"${EVENT_LOG}"
while [ "$#" -gt 0 ]; do
	if [ "$1" = -W ]; then cp "$2" "${STUB_WORKFLOW}"; fi
	shift
done
