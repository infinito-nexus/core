#!/bin/sh
{
	printf '%s ' "$@" | tr '\n' ' ' | sed 's/ $//'
	echo
} >>"$KUBECTL_LOG"
case "$1" in
get)
	[ "$4" != pods ] || KUBECTL_ANSWER=$KUBECTL_PODS
	[ "$4" != jobs ] || KUBECTL_ANSWER=$KUBECTL_JOBS
	cat "$KUBECTL_ANSWER"
	exit
	;;
rollout | logs)
	[ "$2" != "$KUBECTL_FAILS" ]
	exit
	;;
esac
while [ "$1" != "--" ]; do shift; done
shift
[ -z "$KUBECTL_CUT" ] || exec "$@" </dev/null
exec "$@"
