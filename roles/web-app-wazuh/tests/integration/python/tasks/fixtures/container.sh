#!/bin/sh
shift
if [ "$1" = "-i" ]; then
	shift
fi
shift
exec "$@"
