#!/bin/sh
# Param STUB_LOG: receives one line per call.
set -eu
printf '%s\n' "$*" >>"${STUB_LOG:?}"
