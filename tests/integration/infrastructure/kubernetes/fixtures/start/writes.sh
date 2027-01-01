#!/bin/sh
# Env: IMAGE
# Param: $@  each folder the program writes to, or a file it reads there
set -eu
for path in "$@"; do
  if [ -d "$IMAGE$path" ]; then
    : >"$IMAGE$path/written-at-the-start"
  else
    cat "$IMAGE$path"
  fi
done
