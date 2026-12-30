#!/bin/sh
for argument in "$@"; do last="$argument"; done
printf '%s' "$last" > "$STUB_LOG/password"
