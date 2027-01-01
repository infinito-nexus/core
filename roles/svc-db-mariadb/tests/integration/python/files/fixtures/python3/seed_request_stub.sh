#!/usr/bin/env bash
printf '%s\n' "$(basename "$0") $*" >> "${STUB_LOG}"
case "$*" in
  "-m infinito_elector.mariadb_seed request"*)
    printf '%s\n' "${STUB_DONOR}"
    exit "${STUB_REQUEST_CODE:-0}"
    ;;
  *" recv "*)
    exit "${STUB_RECEIVE_CODE:-0}"
    ;;
  "-m infinito_elector.mariadb_seed alone")
    exit "${STUB_ALONE_CODE:-1}"
    ;;
esac
