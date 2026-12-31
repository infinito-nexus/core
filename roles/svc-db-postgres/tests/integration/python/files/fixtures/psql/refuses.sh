#!/bin/sh
printf '%s ' "$@" | tr '\n' ' ' >>"${CALLS}"
echo >>"${CALLS}"
exit 2
