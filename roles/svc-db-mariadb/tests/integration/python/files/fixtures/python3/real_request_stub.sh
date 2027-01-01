#!/usr/bin/env bash
printf '%s\n' "$(basename "$0") $*" >> "${STUB_LOG}"
case "$*" in
  "-m infinito_elector.mariadb_seed request"* | "-m infinito_elector.mariadb_seed withdraw") exec "${REAL_PYTHON}" "$@" ;;
  "-m infinito_elector") exec "${REAL_SLEEP}" 60 ;;
esac
