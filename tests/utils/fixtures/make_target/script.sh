#!/usr/bin/env bash
line="$(realpath --no-symlinks --relative-to="${STUB_ROOT}" "$0")"
for arg in "$@"; do line="${line} $(printf %q "${arg}")"; done
for name in ${STUB_ENV-}; do line="${line} ${name}=${!name-}"; done
printf "%s\n" "${line}" >>"${STUB_LOG}"
exit "0"
