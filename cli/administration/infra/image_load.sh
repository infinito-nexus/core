#!/usr/bin/env bash
# Param: $1 the image; the remaining arguments the inner daemon's docker call.
image="$1"
shift
"$@" image inspect "$image" >/dev/null 2>&1 || docker save "$image" | "$@" load
