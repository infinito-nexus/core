#!/bin/sh
set -eu
: >"$IMAGE/run/nginx.pid"
mkdir -p "$IMAGE/var/cache/nginx/client_temp"
cat "$IMAGE/etc/nginx/nginx.conf"
