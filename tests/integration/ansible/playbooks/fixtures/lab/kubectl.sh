#!/bin/sh
# Env: STAND_IN_STATE STAND_IN_ACCEPTS
if [ "$1" = get ]; then
	[ -e "${STAND_IN_STATE}/restarted" ] && echo "second third" || echo "first"
	exit 0
fi
[ "${STAND_IN_ACCEPTS}" = yes ] && exit 0
grep -q '"runAsUser": 0' && echo 'violates PodSecurity: runAsUser=0' >&2
exit 1
