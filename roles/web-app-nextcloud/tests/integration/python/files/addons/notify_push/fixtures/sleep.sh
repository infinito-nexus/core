#!/bin/sh
# Env:
#   STUB_SLEEPS  file that receives one line per call; the third call fails
#   STUB_BINARY  file the second call makes executable
set -eu
echo "$1" >>"${STUB_SLEEPS:?}"
calls=$(wc -l <"$STUB_SLEEPS")
[ "$calls" -ne 2 ] || chmod +x "${STUB_BINARY:?}"
[ "$calls" -le 2 ]
