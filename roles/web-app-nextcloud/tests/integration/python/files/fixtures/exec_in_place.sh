#!/usr/bin/env bash
# Args:
#   $@  the arguments of `container exec`; the command runs here, with the
#       variables that `-e` names and no other one of the caller
set -euo pipefail

printf '%q ' "$@" >>"${STUB_DIR:?}/calls"
printf '\n' >>"$STUB_DIR/calls"
shift
passed=()
while [[ "$1" == -* ]]; do
  case "$1 $2" in
    "-e "*=*) passed+=("$2") ;;
    "-e "*) passed+=("$2=${!2}") ;;
  esac
  shift 2
done
shift
exec env -i "PATH=$PATH" "STUB_DIR=$STUB_DIR" "${passed[@]}" "$@"
