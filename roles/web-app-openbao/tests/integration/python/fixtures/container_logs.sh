#!/bin/sh
[ "$1" = logs ] || exit 99
cat "$OPENBAO_FAKE_LOG"
