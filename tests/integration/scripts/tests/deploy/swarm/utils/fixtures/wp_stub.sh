#!/bin/sh
case "$2" in
create)
	for arg in "$@"; do
		case "$arg" in --post_title=*) printf '%s' "${arg#--post_title=}" >"${STUB_STORE}" ;; esac
	done
	echo 42
	;;
get) cat "${STUB_STORE}${STUB_SUFFIX}" ;;
esac
