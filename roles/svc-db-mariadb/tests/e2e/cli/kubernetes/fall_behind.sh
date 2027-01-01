#!/bin/sh
# Param: $1 the seconds for which this replica applies no writes; it still receives them
# Param: $2 the database the writes go to
# Param: $3 the SQL that holds them back for @seconds
set -eu

printf '%s\n' "$3" |
	mariadb --user=root --init-command="SET @seconds = $1" "$2" >/dev/null 2>&1 &
