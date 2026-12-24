#!/bin/sh
# Param STUB_CALLS: receives one line per call, the name it was called under and its arguments.
set -eu
printf '%s %s\n' "${0##*/}" "$*" >>"${STUB_CALLS:?}"
