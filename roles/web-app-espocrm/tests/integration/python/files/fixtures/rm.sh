#!/usr/bin/env sh
# Env: ELSEWHERE - the folder a link in place of the removed path leads to
set -eu

/usr/bin/rm "$@"
ln -s "$ELSEWHERE" "$2"
