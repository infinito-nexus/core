#!/usr/bin/env bash
printf '%s\n' "$(basename "$0") $*" >> "${STUB_LOG}"
exec "${REAL_SLEEP}" 30
