#!/bin/sh
[ "$1" = exec ] || exit 99
shift
[ "$1" = -i ] && shift
shift
exec "$@"
