#!/bin/sh
[ "$*" = --print-architecture ] || exit 2
printf '%s\n' "${STUB_ARCHITECTURE:?}"
