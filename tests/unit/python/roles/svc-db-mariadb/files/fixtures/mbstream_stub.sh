#!/usr/bin/env bash
printf '%s\n' "$(basename "$0") $*" >> "${STUB_LOG}"
cat > /dev/null
mkdir -p "$3/mysql"
