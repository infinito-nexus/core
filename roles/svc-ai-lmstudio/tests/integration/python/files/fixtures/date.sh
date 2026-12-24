#!/usr/bin/env bash
# Param: STUB_CLOCK  file holding the seconds the sleep stub moved the clock on
set -eu
now="$(<"${STUB_CLOCK:?}")"
case "$1" in
+%s) echo "${now}" ;;
+%s%N) echo "${now}000000000" ;;
esac
