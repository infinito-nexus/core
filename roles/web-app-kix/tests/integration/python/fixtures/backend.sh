#!/bin/sh
set -eu
cat /etc/passwd >"$IMAGE/tmp/passwd"
: >"$IMAGE/opt/kix/var/run/service.pid"
mkdir -p "$IMAGE/opt/kix/var/tmp/console"
cat "$IMAGE/opt/kix/RELEASE"
