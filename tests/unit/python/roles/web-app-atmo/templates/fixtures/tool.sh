#!/usr/bin/env bash
printf "%s\n" "${0##*/} $*" >>"${STUB_LOG}"
[ "${0##*/} ${1-}" != "${STUB_FAIL-}" ] || exit 1
[ "${0##*/}" != node ] || printf "%s\n" "${STUB_PACKAGE_MANAGER}"
