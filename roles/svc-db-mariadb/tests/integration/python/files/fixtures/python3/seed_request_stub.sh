#!/usr/bin/env bash
printf '%s\n' "$(basename "$0") $*" >> "${STUB_LOG}"
case "$*" in
  "-m infinito_elector.mariadb_seed request"*) printf '%s\n' "${STUB_DONOR}" ;;
esac
