#!/bin/sh
set -eu
if [ -z "${SKIP_CHOWN:-}" ]; then
	echo "chown: /openbao/logs: Operation not permitted" >&2
	exit 1
fi
: >"$IMAGE/openbao/file/vault.db"
: >"$IMAGE/home/openbao/.bao-token"
: >"$IMAGE/tmp/snapshot"
echo "OpenBao server started!"
