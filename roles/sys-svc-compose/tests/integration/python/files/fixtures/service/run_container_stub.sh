#!/usr/bin/env bash
if [ "$1 $2" = "service ls" ]; then
	printf '%s\n' 'pg_elector-m1 image:elector' 'pg_pg-m1 image:pg' 'pg_pg-m2 image:pg'
	exit 0
fi
printf '%s\n' "$@"
exit "${CLIENT_RC}"
