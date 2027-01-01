#!/bin/sh
# Env: CALLS
echo "container $*" >>"$CALLS"
call=$1
shift
case "$call" in
inspect)
	case "$*" in
	*State.Pid*) echo 4711 ;;
	*) echo healthy ;;
	esac
	;;
exec)
	[ "$1" != -i ] || shift
	shift
	exec "$@"
	;;
esac
