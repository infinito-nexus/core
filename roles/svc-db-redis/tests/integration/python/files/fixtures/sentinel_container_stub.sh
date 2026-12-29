#!/usr/bin/env bash
# Param: SENTINEL_ANSWER - master the Sentinel names
# Param: M2_IP           - address of the task of redis-m2
# Param: SILENT          - name or address whose Redis does not answer a PING
[ "$1" = exec ] || exit 0
if [ "$3" = getent ]; then
	[ "$5" = "tasks.redis_redis-m2" ] && printf '%s tasks.redis_redis-m2\n' "${M2_IP}"
	exit 0
fi
if [[ "$5" == *PING* ]]; then
	[ "$7" = "${SILENT}" ] && exit 1
	echo "NOAUTH Authentication required."
	exit 0
fi
printf '%s\n%s\n' "${SENTINEL_ANSWER}" 6379
