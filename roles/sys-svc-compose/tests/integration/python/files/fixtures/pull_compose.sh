#!/usr/bin/env bash
printf "%s\n" "$*" >> "${STUB_LOG}"
if [[ " $* " == *" --pull "* && -n "${STUB_PULL_FAILS:-}" ]]; then
    exit 1
fi
