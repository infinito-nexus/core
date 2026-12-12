#!/usr/bin/env bash
printf '%s\n' "$@" >"${CALLS}"
printf '%s' "${LOG}"
printf '%s' "${ERR}" >&2
exit "${RC}"
