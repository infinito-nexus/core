#!/usr/bin/env bash
url="${*: -1}"
case "${url}" in
  */healthz) code="${HEALTHZ_CODE}" ;;
  *) code="${INVOKE_CODE}" ;;
esac
printf '%s' "${code}"
[ "${code}" != "000" ] || exit 7
