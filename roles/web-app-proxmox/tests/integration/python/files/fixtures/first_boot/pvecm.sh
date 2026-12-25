#!/bin/sh
# Param FAKE_ROOT: root folder of the guest.
# Param STUB_PVECM_STATUS: exit status; only 0 writes the certificates that are missing.
set -eu
[ "$1" = updatecerts ]
[ "${STUB_PVECM_STATUS:?}" -eq 0 ] || exit "$STUB_PVECM_STATUS"
cd "${FAKE_ROOT:?}/etc/pve"
for name in pve-root-ca.pem priv/pve-root-ca.key local/pve-ssl.pem local/pve-ssl.key; do
	[ -e "$name" ] || echo "$name of the deployment" >"$name"
done
