#!/usr/bin/env bash
# Param: STUB_CLOCK  file holding the seconds the date stub answers
# Param: STUB_PACE   seconds the clock moves on for one second asked for
# Param: STUB_UP     named pipe the daemon stub writes a line to once it is up,
#                    put back for the next call
set -eu
read -r state <"${STUB_UP:?}"
echo "${state}" >"${STUB_UP}"
now="$(<"${STUB_CLOCK:?}")"
echo "$((now + $1 * ${STUB_PACE:?}))" >"${STUB_CLOCK}"
