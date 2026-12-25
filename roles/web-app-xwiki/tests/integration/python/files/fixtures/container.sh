#!/bin/sh
set -eu
if [ "$1 $2 $3 $4" != "exec xwiki sh -lc" ]; then
	echo "container $2 is not running" >&2
	exit 1
fi
exec sh -c "$5"
