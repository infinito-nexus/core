#!/usr/bin/env bash
[ "$1 $2" = "exec -i" ] || exit 2
shift 2
passed=()
while [ "$1" = "-e" ]; do
	passed+=("$2")
	shift 2
done
[ "$1" = "piper" ] || exit 3
shift
exec env -i "PATH=${PATH}" "${passed[@]}" "$@"
