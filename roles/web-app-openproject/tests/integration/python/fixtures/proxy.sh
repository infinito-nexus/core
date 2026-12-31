#!/bin/sh
set -eu
cp "$IMAGE/app/docker/prod/Caddyfile.erb" "$IMAGE/etc/caddy/Caddyfile"
cat "$IMAGE/etc/caddy/Caddyfile"
