#!/bin/sh
printf '%s\n' "$*" >>"$FAKE_LOG"
[ -z "$FAKE_FAIL_ON" ] || case "$*" in *"$FAKE_FAIL_ON"*) exit 1 ;; esac
