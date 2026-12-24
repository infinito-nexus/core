#!/bin/sh
# Param FAKE_ROOT: root folder of the guest.
# Param STUB_LOADED: folder that holds, per service, the /etc it read at its last restart.
set -eu
[ "$1" = restart ]
shift
for service; do
	rm -rf "${STUB_LOADED:?}/$service"
	cp -R "${FAKE_ROOT:?}/etc" "$STUB_LOADED/$service"
done
