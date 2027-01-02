#!/usr/bin/env bash
# Param: $1 exec, $2 -i, $3 node, whose files lie under STUB_NODES, $4.. the command it runs
set -euo pipefail
cd "${STUB_NODES:?}/$3"
shift 3
exec "$@"
