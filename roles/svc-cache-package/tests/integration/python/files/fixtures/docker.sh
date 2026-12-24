#!/usr/bin/env bash
# Param: STUB_LOG    file that receives one shell-quoted line per call
# Param: STUB_FAILS  the subcommand that exits 7, empty for none
set -euo pipefail

{
	printf '%s' "${0##*/}"
	printf ' %q' "$@"
	printf '\n'
} >>"${STUB_LOG:?}"

if [ "$1" = "${STUB_FAILS?}" ]; then
	exit 7
fi
