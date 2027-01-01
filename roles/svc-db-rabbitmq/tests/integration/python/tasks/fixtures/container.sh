#!/bin/sh
# Env: STUB_LOG IMAGE_PATH LOGIN_PATH
printf '%s\n' "$*" >>"$STUB_LOG/wrapper"
shift
while [ "${1#-}" != "$1" ]; do
	shift
done
shift
export PATH="$IMAGE_PATH"
if [ "$2" = "-lc" ]; then
	export PATH="$LOGIN_PATH"
fi
exec "$1" -c "$3"
