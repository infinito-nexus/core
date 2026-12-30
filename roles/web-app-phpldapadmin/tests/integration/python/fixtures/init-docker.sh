#!/bin/sh
set -eu
if [ -z "${SKIP_PERM:-}" ]; then
	echo "chmod: /app: Operation not permitted" >&2
	exit 1
fi
printf 'APP_KEY=made-at-the-start\n' >"$IMAGE/app/.env"
: >"$IMAGE/tmp/session"
mkdir -p "$IMAGE/config/caddy" "$IMAGE/data/caddy"
if [ ! -w "$IMAGE/usr/local/bin" ]; then
	echo "sh: frankenphp: Operation not permitted" >&2
	exit 126
fi
exec "$IMAGE/usr/local/bin/frankenphp"
