#!/usr/bin/env bash
# Param: STUB_LOG    file that receives one shell-quoted line per call
# Param: STUB_STACK  directory with `services`, `containers/<service>` and optionally `fails` (a subcommand)
set -euo pipefail

{
	printf '%s' "${0##*/}"
	printf ' %q' "$@"
	printf '\n'
} >>"${STUB_LOG:?}"

while [ "$1" != "--" ]; do
	shift
done
shift

if [ -f "${STUB_STACK:?}/fails" ] && [ "$(cat "${STUB_STACK}/fails")" = "$1" ]; then
	exit 1
fi

case "$1 ${2-}" in
"ps --services") cat "${STUB_STACK}/services" ;;
"ps -q") cat "${STUB_STACK}/containers/$3" ;;
esac
