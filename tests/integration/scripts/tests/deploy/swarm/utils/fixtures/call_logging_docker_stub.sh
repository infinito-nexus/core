#!/usr/bin/env bash
printf '%s\x1f' "$@" >>"${STUB_CALLS}"
printf '\n' >>"${STUB_CALLS}"
