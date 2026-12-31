#!/bin/sh
set -eu
mkdir "$IMAGE/tmp/gitaly-runtime"
cat "$IMAGE/etc/gitaly/gitconfig"
