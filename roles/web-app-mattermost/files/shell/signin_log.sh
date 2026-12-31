#!/usr/bin/env bash
# Param: SIGNIN_LOG_FIELD_LIMIT - most characters a field of a line keeps
# Param: $1 - jq filter that turns an audit record into a sign-in line
# Param: $2... - command to run; it writes its audit records to file descriptor 3
set -euo pipefail

filter=(
	jq --raw-input --compact-output --ascii-output --unbuffered
	--argjson limit "${SIGNIN_LOG_FIELD_LIMIT:?field limit required}"
	--from-file "${1:?jq filter required}"
)
shift

"${filter[@]}" </dev/null
exec 3> >(exec "${filter[@]}")
exec "$@"
