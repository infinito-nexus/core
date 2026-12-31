#!/bin/sh
set -eu
nginx="$IMAGE/etc/nginx"
printf 'uri %s\n' "$PENPOT_PUBLIC_URI" >>"$IMAGE/var/www/app/js/config.js"
cat "$IMAGE/tmp/nginx.conf.template" >"$nginx/nginx.conf"
: >"$nginx/overrides/http.d/resolvers.conf"
: >"$IMAGE/tmp/nginx.pid"
cat "$nginx/nginx.conf" "$nginx/mime.types" "$IMAGE/var/www/app/js/main.js" "$IMAGE/var/www/app/js/config.js"
