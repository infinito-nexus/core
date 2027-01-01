#!/usr/bin/env bash
# Param: STUB_DATADIR - data directory; the file answers beside it exists once the final server runs
printf '%s\n' "$(basename "$0") $*" >> "${STUB_LOG}"
"${REAL_SLEEP}" 1
echo "final server" >> "${STUB_LOG}"
touch "$(dirname "${STUB_DATADIR}")/answers"
exec "${REAL_SLEEP}" 30
