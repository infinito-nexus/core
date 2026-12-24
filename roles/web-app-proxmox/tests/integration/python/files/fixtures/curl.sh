#!/bin/sh
# Param STUB_LOG: receives one line per call.
# Param STUB_DOWNLOAD: file the download delivers; the call fails when it does not exist.
set -eu
printf 'curl %s\n' "$*" >>"${STUB_LOG:?}"
while [ "$1" != -o ]; do
	shift
done
cp "${STUB_DOWNLOAD:?}" "$2"
