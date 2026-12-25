#!/bin/sh
# Env:
#   STUB_DIR  folder of su.sh; fails when it holds no further answer
set -eu
echo "$1" >>"${STUB_DIR:?}/sleeps"
[ -e "$STUB_DIR/$(wc -l <"$STUB_DIR/sleeps")" ]
