#!/bin/sh
set -eu
mkdir -p "$IMAGE/app/tmp/pids"
: >"$IMAGE/tmp/bundler"
private=$(find "$IMAGE/tmp" -maxdepth 0 \( ! -perm -002 -o -perm -1000 \))
[ -n "$private" ] || {
	echo "could not find a temporary directory" >&2
	exit 1
}
cat "$IMAGE/app/config.ru"
