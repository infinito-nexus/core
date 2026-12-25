#!/usr/bin/env bash
[ -n "${RESOLVE_FAILS}" ] && exit "${RESOLVE_FAILS}"
printf 'cid-%s\n' "$2"
