#!/usr/bin/env bash
# Env:
#   LAB_SERVER  directory of the server; holds nginx.conf
set -euo pipefail

: "${LAB_SERVER:?}"

if [[ "$1 $2 $3" != "exec openresty openresty" ]]; then
	echo "container.sh: unknown command: $*" >&2
	exit 1
fi
exec nginx -c "${LAB_SERVER}/nginx.conf" -p "${LAB_SERVER}" "${@:4}"
