#!/bin/sh
# Param: $1 the seconds for which this replica receives no writes
# Param: $2 the SQL that names the process that receives them
set -eu

receiver="$(printf '%s\n' "$2" | psql --no-psqlrc --quiet --tuples-only --no-align)"
kill -STOP "${receiver}"
(
	sleep "$1"
	kill -CONT "${receiver}"
) >/dev/null 2>&1 &
