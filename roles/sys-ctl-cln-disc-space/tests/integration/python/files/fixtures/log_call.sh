#!/usr/bin/env bash
# Param: STUB_LOG (env) - file that receives one line per call.
# Param: STUB_FAILING (env) - start of the logged line of the calls that fail.
call="${0##*/}$(printf ' %q' "$@")"
printf '%s\n' "${call}" >>"${STUB_LOG:?}"
[[ "${call}" != "${STUB_FAILING:?}"* ]]
