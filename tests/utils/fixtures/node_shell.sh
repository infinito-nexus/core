#!/bin/sh
# Param: $0  this shell under the path bin/<host>/sh; the commands it runs find <host> in STUB_NODE
set -eu

STUB_NODE="$(basename "$(dirname "$0")")"
export STUB_NODE
exec /bin/sh "$@"
