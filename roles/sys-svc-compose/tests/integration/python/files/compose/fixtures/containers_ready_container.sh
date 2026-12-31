#!/usr/bin/env bash
case "$1" in
ps)
	[ -z "${FAKE_PS_FAILS}" ] || exit 1
	case "$*" in
	*"--filter label=com.docker.compose.project=demo "*) awk 'NF { print $1 }' <<<"${FAKE_STATES}" ;;
	esac
	;;
inspect)
	[ -z "${FAKE_INSPECT_FAILS}" ] || exit 1
	[ -n "${!#}" ] || exit 1
	printf '%s\n' "${FAKE_STATES}"
	;;
esac
