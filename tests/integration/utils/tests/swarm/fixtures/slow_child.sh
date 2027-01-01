#!/bin/sh
# Param: 1 - file the child writes when it lives long enough
set -eu

(
  sleep 3
  : >"$1"
) &
wait
