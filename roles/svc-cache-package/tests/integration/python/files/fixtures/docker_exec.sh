#!/usr/bin/env bash
# Param: exports STUB_CONTAINER, the container the command runs in
set -euo pipefail

[ "$1" = "exec" ]
shift
if [ "$1" = "-i" ]; then
	shift
else
	exec </dev/null
fi
export STUB_CONTAINER="$1"
shift
exec "$@"
