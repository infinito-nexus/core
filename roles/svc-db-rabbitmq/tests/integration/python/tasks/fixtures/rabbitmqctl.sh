#!/bin/sh
# Env: STUB_LOG
printf '%s\n' "$*" >>"$STUB_LOG/arguments"
cat >"$STUB_LOG/input"
