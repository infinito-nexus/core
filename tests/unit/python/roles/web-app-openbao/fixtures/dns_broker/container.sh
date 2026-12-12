#!/bin/sh
[ "$1" = exec ] || exit 99
shift 3
exec "$@"
