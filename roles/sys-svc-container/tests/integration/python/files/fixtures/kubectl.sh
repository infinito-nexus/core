#!/bin/sh
{
	printf '%s ' "$@" | tr '\n' ' ' | sed 's/ $//'
	echo
} >>"$KUBECTL_LOG"
case "$1" in
get)
	[ "$4" != pods ] || KUBECTL_ANSWER=$KUBECTL_PODS
	[ "$4" != jobs ] || KUBECTL_ANSWER=$KUBECTL_JOBS
	[ "${4#service/}" = "$4" ] || KUBECTL_ANSWER=$KUBECTL_SERVICES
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
[ -z "$KUBECTL_PATH" ] || PATH=$KUBECTL_PATH
[ -z "$KUBECTL_CUT" ] || exec "$@" </dev/null
[ -z "$KUBECTL_THROUGH" ] || exec "$KUBECTL_THROUGH" "$@"
exec "$@"
