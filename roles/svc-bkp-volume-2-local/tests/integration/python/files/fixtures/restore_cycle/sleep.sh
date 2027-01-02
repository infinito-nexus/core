#!/usr/bin/env bash
now="$(date +%s)"
echo "STUB-SLEPT $1" >&2
echo "$((now + $1))" >"${STUB_WORKDIR}/clock"
