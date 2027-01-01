#!/bin/sh
set -eu
mkdir -p "$IMAGE/run/supervisor.conf.d" "$IMAGE/tmp/nginx"
: >"$IMAGE/run/nginx.pid"
: >"$IMAGE/tmp/localtime"
: >"$IMAGE/app/data/secret"
mkdir -p "$IMAGE/app/cache/ssh"
cat "$IMAGE/app/data/python/customize/models.py"
