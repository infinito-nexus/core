#!/usr/bin/env bash
# Param: STUB_LOG      file that receives one line per call
# Param: STUB_ACTIVE   exit status of is-active
# Param: STUB_FAILURE  what start and restart fail with, empty when they work
set -eu
printf '%s\n' "$*" >>"${STUB_LOG:?}"
case "$1" in
is-active) exit "${STUB_ACTIVE:?}" ;;
status) echo "status of $2" ;;
*)
	[ -z "${STUB_FAILURE?}" ] && exit 0
	echo "${STUB_FAILURE}" >&2
	exit 5
	;;
esac
