#!/bin/sh
# Param: $STUB_LOG      file every call is appended to, with the name the stub was called by
# Param: $STUB_FAIL_ON  text of the call that fails; empty fails none
printf '%s %s\n' "${0##*/}" "$*" >>"$STUB_LOG"
[ -z "$STUB_FAIL_ON" ] || case "$*" in *"$STUB_FAIL_ON"*) exit 1 ;; esac
