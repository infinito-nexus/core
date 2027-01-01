#!/bin/sh
# Env: CALLS
echo "nsenter $*" >>"$CALLS"
shift 3
exec "$@"
