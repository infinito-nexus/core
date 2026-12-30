#!/bin/sh
[ "$1 $2 $3" = "--target 4711 --net" ] || exit 1
shift 3
exec "$@"
