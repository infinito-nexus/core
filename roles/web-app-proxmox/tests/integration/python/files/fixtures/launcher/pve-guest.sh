#!/bin/sh
# Param STUB_ASKED: FIFO that receives what the guest was asked to do, empty for a guest that does not answer.
set -eu
[ -n "${STUB_ASKED?}" ]
echo "$*" >"$STUB_ASKED"
