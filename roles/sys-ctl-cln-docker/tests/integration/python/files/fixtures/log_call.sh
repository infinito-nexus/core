#!/usr/bin/env bash
# Param: STUB_LOG (env) - file that receives one line per call.
# Param: STUB_FAILING (env) - name of the program whose calls fail.
{
	printf '%s' "${0##*/}"
	printf ' %q' "$@"
	printf '\n'
} >>"${STUB_LOG:?}"
[ "${0##*/}" != "${STUB_FAILING}" ]
