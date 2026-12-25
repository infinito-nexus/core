#!/bin/sh
# Param: $STUB_SERVER  directory with every file the releases offer, by the last part of its URL
target=/dev/stdout
fail=
case "$1" in -*f*) fail=yes ;; esac
while [ $# -gt 1 ]; do
	[ "$1" != -o ] || target=$2
	shift
done
if [ ! -f "$STUB_SERVER/${1##*/}" ]; then
	[ -z "$fail" ] || exit 22
	echo "404 Not Found" >"$target"
	exit 0
fi
exec cat "$STUB_SERVER/${1##*/}" >"$target"
