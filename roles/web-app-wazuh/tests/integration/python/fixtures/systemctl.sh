#!/usr/bin/env bash
# Param FAKE_CALLS: file the first reload of the units is recorded in
case "$1" in
daemon-reload) grep -qx unit-read "${FAKE_CALLS:?}" || echo unit-read >>"${FAKE_CALLS}" ;;
enable | disable | start | restart | stop) ;;
is-enabled) echo static ;;
show) printf 'LoadState=loaded\nActiveState=inactive\nResult=success\nExecMainStatus=0\n' ;;
--no-pager) printf 'Result=success\nExecMainStatus=0\n' ;;
*)
	echo "systemctl knows no $*" >&2
	exit 1
	;;
esac
