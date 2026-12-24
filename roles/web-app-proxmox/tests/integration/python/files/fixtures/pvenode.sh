#!/bin/sh
# Param STUB_SERVED: the certificate pveproxy serves; `cert set` replaces it.
# Param STUB_SET: installs replaces it, ignores leaves the old one in place, fails exits 1.
set -eu
[ "$1 $2" = "cert set" ]
openssl x509 -in "$3" -noout
openssl pkey -in "$4" -noout
case "${STUB_SET:?}" in
installs) cp "$3" "${STUB_SERVED:?}" ;;
ignores) ;;
fails) exit 1 ;;
esac
