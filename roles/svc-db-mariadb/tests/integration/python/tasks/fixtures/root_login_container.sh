#!/bin/sh
set -eu

case "$1" in
exec)
	sql="$(cat)"
	case "$*" in
	*mariadb-recovery*)
		case "${sql}" in
		*root_pwd*)
			echo "reset" >>"${STUB_ROOT}/calls"
			echo 0 >"${STUB_ROOT}/refusals"
			;;
		esac
		;;
	*)
		refusals="$(cat "${STUB_ROOT}/refusals")"
		if [ "${refusals}" -gt 0 ]; then
			echo "$((refusals - 1))" >"${STUB_ROOT}/refusals"
			cat "${STUB_ROOT}/refusal" >&2
			exit 1
		fi
		;;
	esac
	;;
*)
	echo "$1" >>"${STUB_ROOT}/calls"
	;;
esac
