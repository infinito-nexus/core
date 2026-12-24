#!/usr/bin/env bash
# Args:
#   $0  the name it was called under, logged before the arguments
# Files in STUB_DIR:
#   calls      receives one line per call
#   fail.NAME  makes the program NAME fail when it exists
set -euo pipefail

name="${0##*/}"
{
  printf '%s' "$name"
  printf ' %q' "$@"
  printf '\n'
} >>"${STUB_DIR:?}/calls"
[[ ! -e "$STUB_DIR/fail.$name" ]]
