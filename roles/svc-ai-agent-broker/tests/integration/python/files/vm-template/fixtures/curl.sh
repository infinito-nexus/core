#!/usr/bin/env bash
# Param: STUB_PUBLISHED  folder with the published files, each named like the last path segment of its url
set -eu
url=""
target=""
while [ "$#" -gt 0 ]; do
	case "$1" in
	https://*) url="$1" ;;
	-o)
		target="$2"
		shift
		;;
	esac
	shift
done
[ -f "${STUB_PUBLISHED:?}/${url##*/}" ] || exit 22
cp "${STUB_PUBLISHED}/${url##*/}" "${target}"
