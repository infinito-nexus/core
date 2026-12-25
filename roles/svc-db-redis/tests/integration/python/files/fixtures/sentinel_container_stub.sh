#!/usr/bin/env bash
[ "$1" = exec ] || exit 0
if [ "$3" = getent ]; then
	[ "$5" = "tasks.redis_redis-m2" ] && printf '%s tasks.redis_redis-m2\n' "${M2_IP}"
	exit 0
fi
printf '%s\n%s\n' "${SENTINEL_ANSWER}" 6379
