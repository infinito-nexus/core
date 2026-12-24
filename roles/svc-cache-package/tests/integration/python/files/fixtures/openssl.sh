#!/usr/bin/env bash
# Param: STUB_OPENSSL  the real openssl
set -euo pipefail

if [ "$1" != "genrsa" ]; then
	exec "${STUB_OPENSSL:?}" "$@"
fi

while [ "$1" != "-out" ]; do
	shift
done
exec "${STUB_OPENSSL:?}" genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$2"
