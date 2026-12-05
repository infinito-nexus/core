#!/usr/bin/env bash
line="make"
for arg in "$@"; do line="${line} $(printf %q "${arg}")"; done
printf "%s\n" "${line}" >>"${STUB_LOG}"
exit "0"
