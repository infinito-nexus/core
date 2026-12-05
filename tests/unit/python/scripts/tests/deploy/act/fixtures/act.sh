#!/usr/bin/env bash
# Param: STUB_LOG file that receives act's argv, NUL-separated.
# Param: EVENT_LOG file the call appends the line `act` to.
set -euo pipefail
printf '%s\0' "$@" >"${STUB_LOG}"
printf 'act\n' >>"${EVENT_LOG}"
