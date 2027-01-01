#!/bin/sh
set -eu
mkdir -p "$IMAGE/opt/zammad/tmp/cache" "$IMAGE/var/lib/nginx/body"
cp "$IMAGE/opt/zammad/bin/docker-entrypoint" "$IMAGE/tmp/entrypoint-patched.sh"
echo "resolver 192.0.2.10 valid=5s;" >"$IMAGE/etc/nginx/conf.d/resolver.conf"
cp "$IMAGE/opt/zammad/contrib/nginx/zammad.conf" "$IMAGE/etc/nginx/sites-enabled/default"
cat "$IMAGE/etc/nginx/sites-enabled/default"
