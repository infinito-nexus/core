#!/usr/bin/env bash
url="${!#}"
follow=no
case " $* " in
*" --location "*) follow=yes ;;
esac
printf '%s follow=%s\n' "${url}" "${follow}" >&2
case "${url}" in
*'*'*)
	printf 000
	exit 6
	;;
*://probe.*)
	if [ "${follow}" = yes ]; then
		printf 000
		exit 6
	fi
	printf 302
	;;
*) printf 200 ;;
esac
