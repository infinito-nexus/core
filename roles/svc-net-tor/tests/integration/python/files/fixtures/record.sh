#!/usr/bin/env bash
# Param: STUB_LOG   file that receives one line per call: the process id, the
#                   name it was called under, every argument shell-quoted
# Param: STUB_FAIL  name of the program that fails, empty when all work
set -eu
name="${0##*/}"
{
	printf '%s' "$$ ${name}"
	printf ' %q' "$@"
	echo
} >>"${STUB_LOG:?}"
[ "${name}" != "${STUB_FAIL?}" ]
