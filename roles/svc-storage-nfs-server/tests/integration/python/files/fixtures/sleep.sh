#!/usr/bin/env bash
# Param: STUB_CLOCK  file holding the seconds the date stub answers
set -eu
now="$(<"${STUB_CLOCK:?}")"
echo "$((now + $1))" >"${STUB_CLOCK}"
echo "asleep" >&2
