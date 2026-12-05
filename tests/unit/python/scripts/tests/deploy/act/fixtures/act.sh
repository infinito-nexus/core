#!/usr/bin/env bash
set -euo pipefail
printf '%s\0' "$@" >"${STUB_LOG}"
printf 'act\n' >>"${EVENT_LOG}"
