#!/usr/bin/env bash
# Param: STUB_LOG     file that receives one line per call: the process id, the
#                     name it was called under, every argument shell-quoted
# Param: STUB_FAIL    name of the program that fails, empty when all work
# Param: STUB_ANSWER  what curl prints when it works
set -eu
name="${0##*/}"
printf '%s' "$$ ${name}" >>"${STUB_LOG:?}"
if [ "$#" -gt 0 ]; then
	printf ' %q' "$@" >>"${STUB_LOG}"
fi
echo >>"${STUB_LOG}"
if [ "${name}" = "${STUB_FAIL?}" ]; then
	exit 22
fi
if [ "${name}" = "curl" ]; then
	printf '%s\n' "${STUB_ANSWER?}"
fi
