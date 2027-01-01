#!/bin/sh
set -eu
printf 'location /git/ {}\n' >"$IMAGE/etc/nginx/mig-git.conf"
printf 'location /gh/ {}\n' >"$IMAGE/etc/nginx/mig-github.conf"
mkdir -p "$IMAGE/var/lib/mig/worktrees" "$IMAGE/var/cache/nginx/client_temp"
: >"$IMAGE/run/nginx.pid"
: >"$IMAGE/tmp/artifact"
cat "$IMAGE/etc/nginx/nginx.conf" "$IMAGE/etc/nginx/mig-git.conf" "$IMAGE/etc/nginx/mig-github.conf"
