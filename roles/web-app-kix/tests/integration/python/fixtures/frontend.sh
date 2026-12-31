#!/bin/sh
set -eu
mkdir -p "$IMAGE/tmp/.npm"
cp -R "$IMAGE/opt/kix/dist.d/." "$IMAGE/opt/kix/dist/"
cat "$IMAGE/opt/kix/dist/server/index.js"
