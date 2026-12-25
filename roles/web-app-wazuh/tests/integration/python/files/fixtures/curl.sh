#!/usr/bin/env bash
# Param STUB_LOG:    receives one line per download: the CA files it was told to trust
# Param STUB_TOOL:   the certificate tool it delivers
# Param STUB_STATUS: exit status of the download
set -eu
printf 'trusts [%s]\n' "${CURL_CA_BUNDLE:-}${SSL_CERT_FILE:-}" >>"${STUB_LOG:?}"
[ "${STUB_STATUS:?}" -eq 0 ] || exit "${STUB_STATUS}"
while [ "$1" != --output ]; do
	shift
done
cp "${STUB_TOOL:?}" "$2"
