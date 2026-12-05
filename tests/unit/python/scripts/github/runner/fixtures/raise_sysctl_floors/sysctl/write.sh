#!/usr/bin/env bash
[ "$1" = -w ] || exit 96
printf "%s\n" "$2" >>"${STUB_WRITES}"
