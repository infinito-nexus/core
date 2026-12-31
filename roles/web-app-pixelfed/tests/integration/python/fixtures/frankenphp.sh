#!/bin/sh
set -e
if [ ! -w "$IMAGE/usr/local/bin/frankenphp" ]; then
	echo "exec: frankenphp: Operation not permitted" >&2
	exit 126
fi
: >"$IMAGE/etc/ssl/healthcheck/localhost.key"
: >"$IMAGE/etc/ssl/private/self-signed-web.key"
ln -s ../storage/app/public public/storage
test -f public/index.php
test -f bootstrap/cache/packages.php
: >bootstrap/cache/config.php
: >storage/framework/views/compiled.php
: >"$IMAGE/config/caddy/autosave.json"
: >"$IMAGE/data/caddy/instance.uuid"
: >"$IMAGE/tmp/upload"
echo "FrankenPHP serves"
