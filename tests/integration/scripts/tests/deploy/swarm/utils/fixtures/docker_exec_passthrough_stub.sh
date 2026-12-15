#!/bin/sh
while [ "$1" = exec ]; do
	shift
	while [ "${1#-}" != "$1" ]; do
		case "$1" in
		-u | -e | -w) shift 2 ;;
		*) shift ;;
		esac
	done
	shift
	if [ "$1" = docker ]; then
		shift
	fi
done
exec "$@"
