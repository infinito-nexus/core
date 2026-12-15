#!/usr/bin/env bash
printf '%s\n' "$(basename "$0") $*" >> "${STUB_LOG}"
if [ "$*" = "-m infinito_elector.mariadb_seed request" ]; then
  printf '%s\n' "${STUB_DONOR}"
fi
