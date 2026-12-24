#!/usr/bin/env bash
# Param: STUB_LOG       file that receives one line per call
# Param: STUB_RELEASES  folder with the published files, each named like the last path segment of its url
set -eu
url="${*: -1}"
echo "${url}" >>"${STUB_LOG:?}"
while [ "$1" != "-o" ]; do
	shift
done
[ -f "${STUB_RELEASES:?}/${url##*/}" ] || exit 22
cp "${STUB_RELEASES}/${url##*/}" "$2"
