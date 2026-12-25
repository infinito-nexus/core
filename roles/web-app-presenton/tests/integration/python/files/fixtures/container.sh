#!/bin/sh
[ "$1 $2" = "exec presenton" ] || exit 2
shift 2
exec "$@"
