#!/bin/sh
# Param: FAKE_LOG - file every call is appended to as "<command> <arguments>"
# Param: FAKE_PCENT - usage percent df reports for its only filesystem
if [ "$(basename "$0")" = df ]; then
  printf 'Use%%\n%s%%\n' "$FAKE_PCENT"
  exit 0
fi
printf '%s %s\n' "$(basename "$0")" "$*" >>"$FAKE_LOG"
