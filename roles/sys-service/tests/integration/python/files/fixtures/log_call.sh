#!/usr/bin/env bash
# Param: STUB_LOG (env) - file that receives one line per call.
# Param: STUB_MAIN_PID (env) - answer to `systemctl show --value`.
# Param: STUB_FAILING (env) - regular expression of the logged lines that fail; empty for none.
call="${0##*/}$(printf ' %q' "$@")"
printf '%s\n' "${call}" >>"${STUB_LOG:?}"
[[ "${call}" != "systemctl "*" --value "* ]] || printf '%s\n' "${STUB_MAIN_PID?}"
[[ -z "${STUB_FAILING?}" || ! "${call}" =~ ${STUB_FAILING} ]]
