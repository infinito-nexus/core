#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/shell/pod/test_while_awaited.py
# Arguments:
#   $0     the shell that runs the program
#   $1     the program
#   $2...  its arguments
# Input:
#   nothing, but it stays open as long as the caller waits, and the program ends with it
# Output:
#   that of the program, which takes the place of this shell
set -eu

program="$1"
shift

exec 3<&0
{ read -r _ <&3 || kill "$$"; } >/dev/null 2>&1 &
exec "$0" -c "${program}" "$0" "$@" 3<&- </dev/null
