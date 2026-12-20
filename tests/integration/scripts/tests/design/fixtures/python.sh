#!/usr/bin/env bash
printf "python %s\n" "$*" >>"${STUB_LOG}"
[[ "$4" =~ ^[a-z0-9-]+$ ]] || exit 2
printf "%s/%s\n" "${STUB_ROOT}" "$4"
